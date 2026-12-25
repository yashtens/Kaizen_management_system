"""
kaizen_service.py - Business rules for a kaizen record, shared by all pages:
reading + validating the form, kaizen number generation, photos, search filters.
"""
import io
import os
import re
import uuid
from datetime import date

from flask import abort, current_app
from PIL import Image, ImageOps

from .db import get_db, query
from .helpers import (PQCDSM, STATUSES, clean_text, current_fy, fy_months, fy_of,
                      is_valid_fy, month_key, normalise_pqcdsm, parse_date,
                      parse_number, to_id, today)
from .permissions import MANAGER_ROLES, OWN_DEPT_ENTRY, is_approver
from .i18n import _

# Main SELECT used everywhere a kaizen is shown: adds cell / pillar / theme names.
KAIZEN_SELECT = """
SELECT k.*, c.name AS cell_name, p.name AS pillar_name, t.name AS theme_name,
       CASE WHEN t.name = 'Other' AND IFNULL(k.theme_other, '') <> '' THEN 'Other - ' || k.theme_other
            ELSE t.name END AS theme_display,
       au.name AS approver_name, hu.name AS hod_approver_name, ou.name AS entered_by_name,
       ou.supervisor_id AS owner_supervisor_id
FROM kaizens k
LEFT JOIN cells   c  ON c.id = k.cell_id
LEFT JOIN pillars p  ON p.id = k.pillar_id
LEFT JOIN themes  t  ON t.id = k.theme_id
LEFT JOIN users   au ON au.id = k.approved_by
LEFT JOIN users   hu ON hu.id = k.hod_approved_by
LEFT JOIN users   ou ON ou.id = k.owner_id
"""

# ---------------------------------------------------------------- what must be filled
# Form F/AFPL/QAS/48 has many boxes. Only these few are needed before a kaizen can be
# submitted - everything else can be filled in now or later, by the employee or by the
# coordinator while approving. Change this list to ask for more or less.
REQUIRED_FIELDS = ["cell_id", "machine_id", "idea", "impl_date", "implemented_by"]

METRICS = [("prod_hr", "Prod/Hr"), ("setup_min", "Set-up time (min)"),
           ("toolchange_min", "Tool change time (min)"), ("ppm", "PPM"), ("cost", "Cost (₹)")]


def metrics_labels():
    """METRICS with the labels in the language chosen at login."""
    return [(key, _(label)) for key, label in METRICS]


def get_kaizen(kid):
    k = query(KAIZEN_SELECT + " WHERE k.id = ?", (kid,), one=True)
    if k is None:
        abort(404)
    return k


def masters():
    """Dropdown lists for the kaizen form."""
    return dict(
        cells=query("SELECT id, name, active FROM cells ORDER BY sort_order, name"),
        pillars=query("SELECT id, name, active FROM pillars ORDER BY sort_order, name"),
        themes=query("SELECT id, name, active FROM themes ORDER BY sort_order, name"),
        machines=query("SELECT m.id, m.name, m.code, m.cell_id, m.active, c.name AS cell_name "
                       "FROM machines m LEFT JOIN cells c ON c.id = m.cell_id "
                       "ORDER BY m.sort_order, m.name"),
        employees=query("SELECT id, emp_code, name, cell_id FROM users WHERE active = 1 ORDER BY name"),
    )


def implementer_names(user, limit=3000):
    """
    Names typed before in "Implemented By", offered as suggestions on the kaizen form.
    Other people's drafts stay private, and a department login (Employee, Supervisor, HOD) gets the
    names of its own department only; Admin / coordinator get all.
    """
    where, args = ["TRIM(implemented_by) <> ''", "(status <> 'Draft' OR owner_id = ? OR created_by = ?)"], \
        [user["id"], user["id"]]
    if user["role"] not in MANAGER_ROLES:
        if user["cell_id"]:
            where.append("cell_id = ?")
            args.append(user["cell_id"])
        else:
            where.append("(owner_id = ? OR created_by = ?)")
            args += [user["id"], user["id"]]
    return [r[0] for r in query(f"SELECT implemented_by FROM kaizens WHERE {' AND '.join(where)} "
                                "GROUP BY lower(TRIM(implemented_by)) ORDER BY MAX(id) DESC LIMIT ?",
                                (*args, limit))]


# Boxes of the QAS 48 sheet that are plain text. (form field, label, maximum length)
SHEET_TEXT_FIELDS = [
    ("circle_no", "Circle no. / name", 100),
    ("equipment_no", "Equipment no.", 100),
    ("equipment_name", "Equipment name", 150),
    ("cell_no", "Cell no.", 50),
    ("cell_name_text", "Cell name", 100),
    ("operation", "Operation", 150),
    ("loss_no", "Loss no.", 50),
    ("kaizen_type", "Type", 100),
    ("countermeasure", "Countermeasure", 3000),
    ("bench_mark", "Bench mark", 1000),
    ("target_text", "Target", 1000),
    ("results_text", "Results", 3000),
    # "note" was removed from the form (not used). The column stays, so old notes are kept and still shown.
    ("why1", "Why 1", 1000),
    ("why2", "Why 2", 1000),
    ("why3", "Why 3", 1000),
    ("why4", "Why 4", 1000),
    ("why5", "Why 5", 1000),
    ("root_cause", "Root cause", 2000),
    ("sustain_what", "What to do", 2000),
    ("sustain_how", "How to do", 2000),
    ("sustain_frequency", "Frequency", 200),
    ("reg_no", "Reg. no.", 60),
    ("registered_by", "Registered by", 80),
]

HD_STATUS_CHOICES = ["Planned", "In process", "Done", "Dropped"]
MAX_HD_ROWS = 10


def read_hd_plan(form):
    """Read the 'Scope & plan for horizontal deployment' rows from the form."""
    rows = []
    for i in range(MAX_HD_ROWS):
        equipment = clean_text(form.get(f"hd_equipment_{i}"))[:150]
        target = clean_text(form.get(f"hd_target_{i}"))[:60]
        who = clean_text(form.get(f"hd_resp_{i}"))[:80]
        state = (form.get(f"hd_status_{i}") or "").strip()
        if state not in HD_STATUS_CHOICES:
            state = ""
        if equipment or target or who or state:
            rows.append({"equipment": equipment, "target_date": target,
                         "responsibility": who, "status": state, "sort_order": len(rows)})
    return rows


def save_hd_plan(kaizen_id, rows, commit=False):
    """Replace the horizontal deployment rows of one kaizen."""
    conn = get_db()
    conn.execute("DELETE FROM hd_plan WHERE kaizen_id = ?", (kaizen_id,))
    for i, r in enumerate(rows):
        conn.execute(
            "INSERT INTO hd_plan(kaizen_id, equipment, target_date, responsibility, status, sort_order) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (kaizen_id, r["equipment"], r["target_date"] or None, r["responsibility"] or None,
             r["status"] or None, i))
    if commit:
        conn.commit()


def get_hd_plan(kaizen_id):
    return query("SELECT * FROM hd_plan WHERE kaizen_id = ? ORDER BY sort_order, id", (kaizen_id,))


# ---------------------------------------------------------------- form reading
def _master_id(form, key, table, label, errors, required, old_value):
    """Read a drop-down that points at a master list (cell, pillar, theme, machine)."""
    raw = (form.get(key) or "").strip()
    if not raw:
        if required:
            errors[key] = _("Please select {field}.", field=_(label))
        return None
    value = to_id(raw)
    if value is None:
        errors[key] = _("Please select a valid {field}.", field=_(label))
        return None
    row = query(f"SELECT id, name, active FROM {table} WHERE id = ?", (value,), one=True)
    # An inactive entry is accepted only if the record already had it.
    if row is None or (not row["active"] and value != old_value):
        errors[key] = _("Please select a valid {field}.", field=_(label))
        return None
    return value


def read_kaizen_form(form, user, existing=None, strict=True):
    """
    Validate the Add/Edit Kaizen form.

    Only the few boxes listed in REQUIRED_FIELDS must be filled before submitting -
    the rest of form F/AFPL/QAS/48 can be left blank and completed later.
    Anything that IS typed must still make sense (a date must be a real date,
    a number must be a number), whatever is left blank.

    strict=False ('Save as Draft') does not ask for the required boxes either.
    Returns (data_dict, errors_dict).
    """
    errors, d = {}, {}
    old = (lambda k: existing[k] if k in existing.keys() else None) if existing is not None \
        else (lambda k: None)

    def need(field):
        return strict and field in REQUIRED_FIELDS

    def text(key, label, maxlen=3000):
        value = clean_text(form.get(key)) if maxlen <= 300 else (form.get(key) or "").strip()
        if need(key) and not value:
            errors[key] = _("{field} is required.", field=_(label))
        elif len(value) > maxlen:
            errors[key] = _("{field} is too long (maximum {n} characters).", field=_(label), n=maxlen)
        d[key] = value

    # ---- 1. Where (DEPT / CELL / OPERATION / equipment)
    d["cell_id"] = _master_id(form, "cell_id", "cells", "Department", errors,
                              need("cell_id"), old("cell_id"))
    if user is not None and user["role"] in OWN_DEPT_ENTRY:   # Supervisor / Employee login: own department only
        d["cell_id"] = user["cell_id"]
        errors.pop("cell_id", None)
        if not d["cell_id"] and need("cell_id"):
            errors["cell_id"] = _("Your login has no department. Please ask Admin to set it.")

    # Part / machine is CHOSEN FROM THE LIST, never typed.
    d["machine_id"] = _master_id(form, "machine_id", "machines", "Part / Machine", errors,
                                 need("machine_id"), old("machine_id"))
    machine_code = None
    if d["machine_id"]:
        m = query("SELECT name, code FROM machines WHERE id = ?", (d["machine_id"],), one=True)
        d["part_machine"], machine_code = m["name"], m["code"]
    else:
        # keep the old text (imported rows have a name but no list entry)
        d["part_machine"] = (existing["part_machine"] if existing is not None else "") or ""

    # ---- 2. Type of kaizen (all optional)
    pq, _unknown = normalise_pqcdsm(",".join(l for l in form.getlist("pqcdsm") if l in PQCDSM))
    if need("pqcdsm") and not pq:
        errors["pqcdsm"] = _("Tick at least one of P / Q / C / D / S / M.")
    d["pqcdsm"] = pq

    d["pillar_id"] = _master_id(form, "pillar_id", "pillars", "Pillar", errors,
                                need("pillar_id"), old("pillar_id"))
    d["theme_id"] = _master_id(form, "theme_id", "themes", "Kaizen Theme", errors,
                               need("theme_id"), old("theme_id"))
    d["theme_other"] = None
    if d["theme_id"]:
        theme = query("SELECT name FROM themes WHERE id = ?", (d["theme_id"],), one=True)
        if theme["name"].lower() == "other":
            d["theme_other"] = clean_text(form.get("theme_other"))[:150]
            if strict and not d["theme_other"]:
                errors["theme_other"] = _("Please write the theme (you selected 'Other').")

    # ---- 3. The story: idea, before, countermeasure, after, benefit
    text("idea", "Kaizen Idea")
    text("before_text", "Before Status")
    text("after_text", "After Status")
    text("benefit", "Benefit")
    for key, label, maxlen in SHEET_TEXT_FIELDS:
        text(key, label, maxlen)
    # Equipment no. comes from the Parts / Machines list unless someone typed one
    if not d["equipment_no"] and machine_code:
        d["equipment_no"] = machine_code

    for side in ("before", "after"):
        for key, label in METRICS:
            name = f"{side}_{key}"
            d[name] = parse_number(form.get(name), f"{_(side.title())} {_(label)}", errors, name)

    # ---- 4. Dates. Implementation date drives the month and the financial year.
    def date_field(key, label, allow_future=False):
        raw = (form.get(key) or "").strip()
        value = parse_date(raw)
        if raw and value is None:
            errors[key] = _("Please enter a valid date.")
            return None
        if value and not allow_future and value > today():
            errors[key] = _("{field} cannot be a future date.", field=_(label))
            return None
        if value is None and need(key):
            errors[key] = _("{field} is required.", field=_(label))
        return value

    impl = date_field("impl_date", "Implementation Date")
    d["impl_date"] = impl.isoformat() if impl else None
    d["month_key"] = month_key(impl) if impl else None
    d["fy"] = fy_of(impl) if impl else None

    start = date_field("kaizen_start", "Kaizen start date")
    finish = date_field("kaizen_finish", "Finished date")
    d["kaizen_start"] = start.isoformat() if start else None
    d["kaizen_finish"] = finish.isoformat() if finish else None
    if start and finish and finish < start:
        errors["kaizen_finish"] = _("Finished date cannot be before the kaizen start date.")

    reg = date_field("reg_date", "Reg. date")
    d["reg_date"] = reg.isoformat() if reg else None

    # ---- 5. Who did it
    # Shop-floor workers have no login: the supervisor types the name of the worker who did the
    # kaizen. owner_id = the login that entered it, so that supervisor keeps "own kaizen" rights
    # (edit until the HOD approves, request corrections later).
    d["owner_id"] = existing["owner_id"] if existing is not None else user["id"]
    d["implemented_by"] = clean_text(form.get("implemented_by"))[:80]
    if not d["implemented_by"] and need("implemented_by"):
        errors["implemented_by"] = _("Please write the name of the employee who did the kaizen.")
    team = [clean_text(x) for x in re.split(r"[,;\n]", form.get("team_members") or "") if clean_text(x)]
    d["team_members"] = ", ".join(dict.fromkeys(team))[:500] or None

    # ---- 6. Horizontal deployment
    d["hd_applicable"] = parse_number(form.get("hd_applicable"), _("HD Applicability"), errors,
                                      "hd_applicable", integer=True) or 0
    d["hd_implemented"] = parse_number(form.get("hd_implemented"), _("HD Implementation Status"), errors,
                                       "hd_implemented", integer=True) or 0
    if d["hd_implemented"] > d["hd_applicable"] and "hd_implemented" not in errors:
        errors["hd_implemented"] = _("HD implemented cannot be more than HD applicability.")

    # ---- 7. MP (model point / best practice)
    d["mp_worthy"] = "Yes" if form.get("mp_worthy") == "Yes" else "No"
    d["mp_date"], d["mp_forwarded"] = None, None
    if d["mp_worthy"] == "Yes":
        mp = parse_date(form.get("mp_date"))
        if (form.get("mp_date") or "").strip() and mp is None:
            errors["mp_date"] = _("Please enter a valid MP date.")
        d["mp_date"] = mp.isoformat() if mp else None
        d["mp_forwarded"] = "Yes" if form.get("mp_forwarded") == "Yes" else "No"

    # ---- 8. Cost. Total = material + labour when either is given.
    d["material_cost"] = parse_number(form.get("material_cost"), _("Material cost"), errors, "material_cost")
    d["labour_cost"] = parse_number(form.get("labour_cost"), _("Labour cost"), errors, "labour_cost")
    typed_total = parse_number(form.get("cost_incurred"), _("Cost Incurred"), errors, "cost_incurred")
    if d["material_cost"] is not None or d["labour_cost"] is not None:
        d["cost_incurred"] = (d["material_cost"] or 0) + (d["labour_cost"] or 0)
    else:
        d["cost_incurred"] = typed_total
    d["cost_saved"] = parse_number(form.get("cost_saved"), _("Cost Saved per Year"), errors, "cost_saved")
    return d, errors


# ---------------------------------------------------------------- photos
PHOTO_NAME_RE = re.compile(r"^[a-f0-9]{32}\.jpg$")


MAX_PHOTO_PIXELS = 60_000_000      # 60 megapixels - more than any phone camera's normal photo


def save_photo(file_storage):
    """
    Save an uploaded photo as a compressed JPEG. Returns (filename, error).
    The browser already shrinks photos; this is a second safety step.
    """
    if not file_storage or not file_storage.filename:
        return None, None
    data = file_storage.read()
    if len(data) > current_app.config["MAX_PHOTO_BYTES"]:
        return None, _("Photo is larger than 2 MB. Please choose a smaller photo.")
    side = current_app.config["PHOTO_MAX_SIDE_PX"]
    try:
        img = Image.open(io.BytesIO(data))
        # The size is read from the file header without decoding: a small file that claims a huge
        # picture would need gigabytes of memory to open, so it is refused here (phones: 12-50 MP).
        if img.width * img.height > MAX_PHOTO_PIXELS:
            return None, _("This file is not a valid photo (use JPG or PNG).")
        if img.format == "JPEG":
            img.draft("RGB", (side * 2, side * 2))      # decode big JPEGs at reduced size: much faster
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((side, side))
    except Exception:  # noqa: BLE001 - any unreadable file
        return None, _("This file is not a valid photo (use JPG or PNG).")
    name = uuid.uuid4().hex + ".jpg"
    img.save(os.path.join(current_app.config["UPLOAD_FOLDER"], name), "JPEG", quality=72, optimize=True)
    return name, None


def delete_photo(name):
    if name and PHOTO_NAME_RE.match(name):
        path = os.path.join(current_app.config["UPLOAD_FOLDER"], name)
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------- kaizen number
def assign_number(kid, commit=True):
    """
    Give a kaizen its number KZ-<FY>-<running no.> if it has none yet.
    FY is taken from the implementation date (or today if no date).
    Done in ONE SQL statement, so two people submitting at the same moment
    can never get the same number.
    """
    conn = get_db()
    row = conn.execute("SELECT kaizen_no, fy FROM kaizens WHERE id = ?", (kid,)).fetchone()
    if row["kaizen_no"]:
        return row["kaizen_no"]
    fy = row["fy"] or current_fy()
    next_seq = "(SELECT IFNULL(MAX(no_seq), 0) + 1 FROM kaizens WHERE no_fy = :fy)"
    conn.execute(
        f"UPDATE kaizens SET no_fy = :fy, no_seq = {next_seq}, "
        f"kaizen_no = 'KZ-' || :fy || '-' || printf('%04d', {next_seq}) WHERE id = :id",
        {"fy": fy, "id": kid})
    if commit:
        conn.commit()
    return conn.execute("SELECT kaizen_no FROM kaizens WHERE id = ?", (kid,)).fetchone()[0]


# ---------------------------------------------------------------- search filters
FILTER_KEYS = ["q", "fy", "month", "cell", "pillar", "letter", "theme", "who", "mp", "status", "date_from", "date_to"]


def like_pattern(text):
    """Text for a LIKE ... ESCAPE '\\' search: % and _ typed by the person are searched as they are."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def find_copy_sources(user, ref, limit=10):
    """
    'Copy from existing kaizen' box -> the kaizens matching what the person typed, newest first.
    Tried in this order; the first step that finds something wins:
      1. the kaizen no.        KZ-2627-0034  (any case; spaces, dashes or slashes do not matter)
      2. a number alone        541 = old Excel no., 34 / 0034 = running number (KZ-....-0034)
         (both are tried together, so the person never gets the wrong kaizen without choosing)
      3. the part / machine name, or a piece of it
    Only kaizens this person may copy are returned (permissions.can_copy); drafts never.
    One row = copy it; several = let the person choose; none = not found.
    """
    from .permissions import can_copy
    ref = (ref or "").strip()[:80]
    if not ref:
        return []
    steps = []
    key = re.sub(r"[^0-9A-Za-z]", "", ref).upper()
    if key and not ref.isdigit():
        steps.append(("UPPER(REPLACE(REPLACE(REPLACE(k.kaizen_no, '-', ''), ' ', ''), '/', '')) = ?", (key,)))
    if ref.isdigit():
        n = int(ref)
        steps.append(("(TRIM(k.legacy_no) IN (?, ?) OR k.no_seq = ?)", (ref, str(n), n)))
    else:
        steps.append(("TRIM(k.legacy_no) = ? COLLATE NOCASE", (ref,)))
        steps.append(("k.part_machine LIKE ? ESCAPE '\\'", (like_pattern(ref),)))
    for where, args in steps:
        rows = query(KAIZEN_SELECT + f" WHERE k.status <> 'Draft' AND {where} "
                     "ORDER BY k.status = 'Approved' DESC, k.id DESC LIMIT 200", args)
        rows = [r for r in rows if can_copy(user, r)]
        if rows:
            return rows[:limit]
    return []


def build_filters(args, user, force_cell=None):
    """
    Turn the filter boxes (?fy=2526&cell=3...) into a SQL WHERE clause.
    Used by the Register page and the Excel export, so both always match.
    Returns (where_sql, params, cleaned_filters).
    """
    f = {k: (args.get(k) or "").strip() for k in FILTER_KEYS}
    where, params = ["k.status <> 'Draft'"], []

    # Employees see only approved kaizens in the register; approvers may pick a status.
    if not is_approver(user):
        f["status"] = "Approved"
    elif f["status"] not in STATUSES[1:] and f["status"] != "all":
        f["status"] = "Approved"
    if f["status"] != "all":
        where.append("k.status = ?")
        params.append(f["status"])
    # A HOD sees pending (Submitted/Returned) kaizens of their own department only.
    if user["role"] == "hod" and f["status"] != "Approved":
        where.append("(k.status = 'Approved' OR k.cell_id = ?)")
        params.append(user["cell_id"] or -1)

    if is_valid_fy(f["fy"]):
        months = fy_months(f["fy"])
        where.append("k.month_key BETWEEN ? AND ?")
        params += [months[0], months[-1]]
    else:
        f["fy"] = ""
    if re.fullmatch(r"\d{4}-\d{2}", f["month"]):
        where.append("k.month_key = ?")
        params.append(f["month"])
    else:
        f["month"] = ""
    # Date range on the implementation date (YYYY-MM-DD from the date boxes)
    for key in ("date_from", "date_to"):
        try:
            f[key] = date.fromisoformat(f[key]).isoformat() if f[key] else ""
        except ValueError:
            f[key] = ""
    if f["date_from"] and f["date_to"] and f["date_from"] > f["date_to"]:
        f["date_from"], f["date_to"] = f["date_to"], f["date_from"]      # typed the wrong way round
    if f["date_from"]:
        where.append("k.impl_date >= ?")
        params.append(f["date_from"])
    if f["date_to"]:
        where.append("k.impl_date <= ?")
        params.append(f["date_to"])

    if force_cell is not None:
        f["cell"] = str(force_cell)
    for key, col in (("cell", "k.cell_id"), ("pillar", "k.pillar_id"), ("theme", "k.theme_id")):
        value = to_id(f[key], allow_negative=True)
        if value is not None:
            where.append(f"{col} = ?")
            params.append(value)
        else:
            f[key] = ""
    if f["letter"] in PQCDSM:
        where.append("instr(k.pqcdsm, ?) > 0")
        params.append(f["letter"])
    else:
        f["letter"] = ""
    if f["mp"] in ("Yes", "No"):
        where.append("k.mp_worthy = ?")
        params.append(f["mp"])
    else:
        f["mp"] = ""
    if f["who"]:
        where.append("(k.implemented_by LIKE ? OR IFNULL(k.team_members, '') LIKE ?)")
        params += [f"%{f['who']}%"] * 2
    if f["q"]:
        where.append("(k.kaizen_no LIKE ? OR k.legacy_no LIKE ? OR k.part_machine LIKE ? "
                     "OR k.idea LIKE ? OR k.benefit LIKE ?)")
        params += [f"%{f['q']}%"] * 5
    return " AND ".join(where), params, f


def fy_choices():
    """FYs that have data, plus current FY - for filter dropdowns (newest first)."""
    rows = query("SELECT DISTINCT fy FROM kaizens WHERE fy IS NOT NULL")
    fys = {r["fy"] for r in rows} | {current_fy()}
    return sorted(fys, reverse=True)


# ---------------------------------------------------------------- printed kaizen idea sheet
# Activity columns exactly as printed on AFPL form F/AFPL/QAS/48 (the Excel "KAIZEN IDEA SHEET").
SHEET_PILLARS = ["KK", "JH", "QM", "PM", "SHE", "OT", "DM", "E&T", "PPC"]
SHEET_MIN_HD_ROWS = 3          # the paper form always shows at least three deployment lines


def _letters(text):
    return re.sub(r"[^A-Z]", "", (text or "").upper())


def sheet_view(k, hd_rows):
    """Values for the printed kaizen idea sheet (templates/kaizen/_qas_sheet.html)."""
    pillar = _letters(k["pillar_name"])
    ticked = next((p for p in SHEET_PILLARS if pillar and _letters(p) == pillar), None)

    team, seen = [], set()
    for part in re.split(r"[,;\n]+", f"{k['implemented_by'] or ''},{k['team_members'] or ''}"):
        name = part.strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            team.append(name)

    bars = []                               # before / after chart under RESULTS, like the Excel sheet
    for key, label in metrics_labels():
        b, a = k[f"before_{key}"], k[f"after_{key}"]
        if b is None and a is None:
            continue
        top = max(abs(b or 0), abs(a or 0)) or 1
        bars.append({"label": label, "before": b, "after": a,
                     "before_pct": round(abs(b or 0) * 100 / top), "after_pct": round(abs(a or 0) * 100 / top)})

    material, labour, total = k["material_cost"], k["labour_cost"], k["cost_incurred"]
    if total is None and (material is not None or labour is not None):
        total = (material or 0) + (labour or 0)

    rows = [dict(r) for r in hd_rows]
    rows += [{} for _ in range(max(0, SHEET_MIN_HD_ROWS - len(rows)))]
    cfg = current_app.config
    return {"vendor_code": cfg.get("SHEET_VENDOR_CODE", ""), "vendor_name": cfg.get("SHEET_VENDOR_NAME", ""),
            "cluster": cfg.get("SHEET_CLUSTER", ""),
            "pillars": SHEET_PILLARS, "ticked": ticked,
            "other_pillar": k["pillar_name"] if k["pillar_name"] and not ticked else "",
            "team": team, "bars": bars, "material": material, "labour": labour, "total": total,
            "whys": [k[f"why{i}"] for i in range(1, 6)], "hd_rows": rows}
