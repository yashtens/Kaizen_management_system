"""
kaizen_import.py - Load the old Kaizen Excel register into the portal.

Used by BOTH:
  * the admin page  Import Excel  (kaizen/views/imports.py), and
  * the command-line script  scripts/import_excel.py .

Every row of the register becomes an Approved, Imported kaizen. Summary sheets
are NOT imported - the dashboard calculates those totals itself.

Supervisor import (only_cell / submit_by given, from the Import Excel page):
  only rows of the Supervisor's own department are taken (blank department = own one),
  nothing is added to the Department, Pillar or Parts / Machines lists, and every row becomes a
  normal 'Submitted' kaizen of that Supervisor - it waits for the HOD, then Admin (never approved
  straight away). "Implemented by" is linked only to the Supervisor or one of their own Employee
  logins; any other name is kept as text.

Clean-up done automatically:
  - Sheet: "Kaizen all department"; if not found, the sheet that has a
    "Kaizen Idea" heading is used. The heading row is found automatically
    (normally row 3).
  - Cell names trimmed and tidied ("CORE SHOP" -> "Core Shop"); close
    misspellings join the existing cell ("FETLING" -> "Fettling"); new cells are
    added to the Cells list.
  - Pillar: only codes (JH, KK, PM, QM, SHE, ET...) are accepted. Anything else
    (e.g. a person's name) is left blank and reported.
  - Free-text themes are mapped to the Theme list by keyword.
  - HD columns: "NO", "_", "-", blank -> 0; "1(GDC)" -> 1.
  - P/Q/C/D/S/M normalised; MP Worthy blank -> "No".
  - Month filled from Implementation Date (and date from Month when the date is
    blank - this is reported).
  - Each row gets a new number KZ-<FY>-<no.>; the old Sr. No. is kept as "Old no.".

Three ways to load (mode):
  add      - add only rows that are not in the portal yet (same date, cell,
             part and idea = already there). Safe to repeat with a newer file.
  replace  - delete the rows imported earlier, then load the file again.
  refuse   - stop if anything was imported before (old script behaviour).

This module never commits: the caller commits (real import) or rolls back
(check only).
"""
import difflib
import os
import re
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from .db import _seed_machines
from .helpers import fy_of, normalise_pqcdsm, smart_title


def N_(text):
    """Marks a text for translation (scripts/i18n_check.py finds it); it is translated when shown."""
    return text


DEFAULT_SHEET = "Kaizen all department"
EXTENSIONS = (".xlsx", ".xlsm", ".xls")
MODES = ("add", "replace", "refuse")

# Header text (letters/digits only, lower case) -> field. First match wins.
HEADER_SYNONYMS = {
    "legacy_no": ["srno", "sno", "slno", "srnum", "kaizenno", "kaizennumber", "kzno"],
    "cell": ["celldepartment", "cell", "department", "dept", "cellname", "deptname"],
    "part_machine": ["partnamemachinename", "partmachinename", "partname", "machinename", "partmachine"],
    "pqcdsm": ["pqcdsm", "pqcdsme"],
    "pillar": ["pillarname", "pillar"],
    "theme": ["kaizentheme", "theme"],
    "idea": ["kaizenidea", "idea", "kaizendescription"],
    "before_text": ["beforestatus", "before", "beforekaizen"],
    "after_text": ["afterstatus", "after", "afterkaizen"],
    "benefit": ["benefits", "benefit", "result"],
    "impl_date": ["kaizenimplementationdate", "implementationdate", "dateofimplementation", "impldate",
                  "implementeddate", "kaizendate", "date"],
    "month": ["month"],
    "implemented_by": ["implementedby", "nameofemployee", "employeename", "doneby", "name"],
    "hd_applicable": ["hdapplicabilitynos", "hdapplicability", "hdapplicable"],
    "hd_implemented": ["hdimplementationstatusnos", "hdimplementationstatus", "hdimplemented", "hdimplementation"],
    "mp_worthy": ["mpworthy"],
    "mp_date": ["mpdate"],
    "mp_forwarded": ["mpforwardedtodm", "mpforwarded"],
    "cost_incurred": ["costincurred", "costincured", "cost"],
    "cost_saved": ["costsavedperyear", "costsaved", "savingperyear", "saving", "savings"],
}
# Columns that must be found, with the name shown to the user
NEEDED_COLUMNS = {"cell": N_("Cell / Department"), "impl_date": N_("Kaizen Implementation date"),
                  "idea": N_("Kaizen Idea")}
REQUIRED_TEXT = {"part_machine": N_("Part / Machine name"), "idea": N_("Kaizen idea"),
                 "before_text": N_("Before status"), "after_text": N_("After status"), "benefit": N_("Benefit")}

# Free-text themes in the old sheet are mapped to the Theme master list by keyword.
# Checked in this order; the first keyword found wins. No match -> "Other" (text kept).
THEME_KEYWORDS = [
    ("Safety", ["safety", "safe", "accident", "injury", "ppe"]),
    ("Set-up time reduction", ["set up", "setup", "set-up", "smed", "changeover", "change over", "tool change",
                               "die change"]),
    ("5S", ["5s", "5's", "1's", "2's", "1,s", "2,s", " 1s", " 2s", "sort", "shine", "housekeeping", "visual",
            "identification", "tagging", "space utili"]),
    ("Energy saving", ["energy", "power", "electric", "heat loss", "gas", "fuel", "lpg", "compressed air"]),
    ("Quality improvement", ["quality", "rejection", "defect", "porosity", "ppm", "blow hole", "leak", "mixup",
                             "mix up", "rework", "yield", "pass through", "damage", "poka", "pokayoke"]),
    ("Productivity improvement", ["productivity", "production", "cycle time", "output", "shot", "flexib", "flaxib",
                                  "breakdown"]),
    ("Cost saving", ["cost", "saving", "save", "reduce consumption", "scrap"]),
]
# Words written in the HD columns that simply mean zero
ZERO_WORDS = {"", "-", "_", "__", "no", "na", "n/a", "nil", "none", "not applicable", "0"}
# Cell names closer than this (0-1) to an existing cell are treated as the same cell
CELL_SIMILARITY = 0.85
# The heading row is searched for in the first rows of a sheet
HEADER_SEARCH_ROWS = 25


class ImportError_(Exception):
    """A problem with the whole file (not one row). msg is an English text with {place-holders}."""

    def __init__(self, msg, **params):
        super().__init__(msg.format(**params) if params else msg)
        self.msg, self.params = msg, params


def norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def map_headers(header_cells):
    """Return {field: column_index} and a list of unmapped header texts."""
    mapping, unmapped = {}, []
    normalised = [norm(h) for h in header_cells]
    for field, synonyms in HEADER_SYNONYMS.items():          # pass 1: exact
        for i, h in enumerate(normalised):
            if h and h in synonyms and i not in mapping.values() and field not in mapping:
                mapping[field] = i
    for field, synonyms in HEADER_SYNONYMS.items():          # pass 2: starts with
        if field in mapping:
            continue
        for i, h in enumerate(normalised):
            if h and i not in mapping.values() and any(len(s) >= 5 and h.startswith(s) for s in synonyms):
                mapping[field] = i
                break
    for i, h in enumerate(header_cells):
        if h not in (None, "") and i not in mapping.values():
            unmapped.append(str(h).strip())
    return mapping, unmapped


DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%d-%m-%y", "%d/%m/%y", "%d.%m.%y",
                "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %B %Y"]
MONTH_FORMATS = ["%B %Y", "%b %Y", "%b-%y", "%B-%y", "%b-%Y", "%B-%Y", "%b'%y", "%B'%y", "%b %y", "%B %y",
                 "%m-%Y", "%m/%Y"]


def parse_any_date(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 30000 < v < 60000:        # Excel serial number
        return date.fromordinal(date(1899, 12, 30).toordinal() + int(v))
    s = str(v).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def parse_month(v):
    """Return 'YYYY-MM' from a Month cell, or None."""
    if v is None or v == "":
        return None
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m")
    s = re.sub(r"\s+", " ", str(v).strip().replace("’", "'"))
    for fmt in MONTH_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m")
        except ValueError:
            pass
    return None


def to_int(v):
    """
    HD numbers. Returns (number, status): status 'ok', 'partial' (number taken from
    text like '1(GDC)') or 'bad' (no number found -> 0).
    """
    if v is None or str(v).strip().lower() in ZERO_WORDS:
        return 0, "ok"
    if isinstance(v, (int, float)):
        return (int(v), "ok") if v >= 0 and v == int(v) else (max(int(v), 0), "bad")
    s = str(v).replace(",", "").strip()
    try:
        f = float(s)
        return (int(f), "ok") if f >= 0 and f == int(f) else (max(int(f), 0), "bad")
    except ValueError:
        m = re.match(r"\s*(\d+)", s)
        return (int(m.group(1)), "partial") if m else (0, "bad")


def to_money(v):
    if v is None or str(v).strip() in ("", "-", "NA", "N/A", "na"):
        return None, True
    try:
        f = float(re.sub(r"[₹,\s]|rs\.?|inr", "", str(v).lower()))
        return (f, f >= 0)
    except ValueError:
        return None, False


def yes_no(v, blank=None):
    s = str(v or "").strip().lower()
    if s in ("yes", "y", "1", "true", "done"):
        return "Yes"
    if s in ("no", "n", "0", "false", "-", "na", "n/a"):
        return "No"
    return blank


class Lookup:
    """Case/space-insensitive lookup of a master list, adding new entries when needed."""

    def __init__(self, conn, table, tidy):
        self.conn, self.table, self.tidy = conn, table, tidy
        self.by_key = {norm(r["name"]): (r["id"], r["name"]) for r in conn.execute(f"SELECT id, name FROM {table}")}
        self.added = []

    def find(self, raw):
        return self.by_key.get(norm(raw))

    def name_of(self, item_id):
        return next((n for i, n in self.by_key.values() if i == item_id), "")

    def find_similar(self, raw, cutoff):
        """Close spelling match, e.g. 'FETLING' -> 'Fettling'. Returns (id, name) or None."""
        key = norm(raw)
        if len(key) < 5:
            return None
        best = difflib.get_close_matches(key, [k for k in self.by_key if len(k) >= 5], n=1, cutoff=cutoff)
        return self.by_key[best[0]] if best else None

    def get_or_add(self, raw, similar_cutoff=None):
        """Returns (id, how) where how is 'found', 'similar' or 'added'."""
        hit = self.find(raw)
        if hit:
            return hit[0], "found"
        if similar_cutoff:
            hit = self.find_similar(raw, similar_cutoff)
            if hit:
                self.by_key[norm(raw)] = hit          # remember the alias for later rows
                return hit[0], "similar"
        name = self.tidy(raw)
        order = self.conn.execute(f"SELECT IFNULL(MAX(sort_order), 0) + 1 FROM {self.table}").fetchone()[0]
        new_id = self.conn.execute(f"INSERT INTO {self.table}(name, sort_order) VALUES (?, ?)", (name, order)).lastrowid
        self.by_key[norm(name)] = (new_id, name)
        self.by_key[norm(raw)] = (new_id, name)
        self.added.append(name)
        return new_id, "added"


def map_theme(raw, themes):
    """
    Map a free-text theme to the master list.
    Returns (theme_id, theme_other_text, how) - how is 'exact', 'keyword' or 'other'.
    """
    hit = themes.find(raw)
    if hit:
        return hit[0], None, "exact"
    text = " " + re.sub(r"\s+", " ", str(raw).lower()) + " "
    for theme_name, words in THEME_KEYWORDS:
        if any(w in text for w in words):
            hit = themes.find(theme_name)
            if hit:
                return hit[0], None, "keyword"
    other = themes.find("Other")
    return (other[0] if other else None), str(raw).strip()[:150], "other"


def looks_like_pillar_code(raw):
    """Pillar codes are short words like JH, KK, PM, QM, SHE, ET - not person names."""
    return bool(re.fullmatch(r"[A-Za-z]{2,5}", str(raw).strip()))


# ------------------------------------------------------------------ reading the file
def _xls_sheets(path):
    """Old .xls files (Excel 97-2003) through xlrd: [(title, rows)]."""
    try:
        import xlrd
    except ImportError:
        raise ImportError_(N_("Old .xls files cannot be read on this server. "
                              "Please open the file in Excel and save it as .xlsx."))
    book = xlrd.open_workbook(path)
    out = []
    for sh in book.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate_as_datetime(cell.value, book.datemode))
                    except (ValueError, OverflowError):
                        row.append(cell.value)
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append(None)
                else:
                    row.append(cell.value)
            rows.append(tuple(row))
        out.append((sh.name, rows))
    return out


def _xlsx_sheets(path):
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        return [(ws.title, list(ws.iter_rows(values_only=True))) for ws in wb.worksheets]
    finally:
        wb.close()


def find_header_row(rows):
    """Row number (1-based) whose cells include a 'Kaizen Idea' heading, or None."""
    for i, row in enumerate(rows[:HEADER_SEARCH_ROWS], start=1):
        if any(norm(v) == "kaizenidea" for v in row or ()):
            return i
    return None


def read_workbook(path, sheet_name=DEFAULT_SHEET, header_row=None):
    """
    Open an Excel file and pick the register sheet.
    Returns dict(sheet, rows, header_row, notes, sheets). Raises ImportError_ for an unusable file.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in EXTENSIONS:
        raise ImportError_(N_("Please choose an Excel file (.xlsx or .xls)."))
    try:
        sheets = _xls_sheets(path) if ext == ".xls" else _xlsx_sheets(path)
    except ImportError_:
        raise
    except Exception:  # noqa: BLE001 - corrupt, password-protected or not really Excel
        raise ImportError_(N_("This file could not be read. Please save it again in Excel as .xlsx and retry."))
    names = [t.strip() for t, _r in sheets]
    notes = []
    chosen = None
    wanted = (sheet_name or "").strip()
    if wanted:
        chosen = next(((t, r) for t, r in sheets if t.strip().lower() == wanted.lower()), None)
    if chosen is None:
        chosen = next(((t, r) for t, r in sheets if find_header_row(r)), None)
        if chosen and wanted:
            notes.append((N_("Sheet '{wanted}' not found - using sheet '{sheet}' (it has a 'Kaizen Idea' column)."),
                          {"wanted": wanted, "sheet": chosen[0].strip()}))
    if chosen is None:
        raise ImportError_(N_("No sheet with a 'Kaizen Idea' column was found. Sheets in the file: {sheets}"),
                           sheets=", ".join(names))
    title, rows = chosen
    if not header_row:
        header_row = find_header_row(rows) or 3
    if len(rows) < header_row:
        raise ImportError_(N_("The sheet '{sheet}' has no data."), sheet=title.strip())
    return {"sheet": title.strip(), "rows": rows, "header_row": header_row, "notes": notes, "sheets": names}


# ------------------------------------------------------------------ the import itself
def _dup_key(impl_date, cell_id, part, idea):
    return (impl_date, cell_id or 0, norm(part)[:60], norm(idea)[:200])


def import_rows(conn, rows, header_row, mode="add", now=None, only_cell=None, submit_by=None):
    """
    Load the data rows (after header_row) into the kaizens table on conn.
    Does NOT commit. Returns a result dict; raises ImportError_ for whole-file problems.
    only_cell + submit_by: Supervisor import (see the module notes) - always mode 'add'.
    """
    if mode not in MODES:
        raise ValueError(mode)
    supervisor = submit_by is not None
    if supervisor and (mode != "add" or not only_cell):
        raise ValueError("a Supervisor import adds rows of one department only")
    new_ids = []
    header = list(rows[header_row - 1])
    mapping, unmapped = map_headers(header)
    missing = [NEEDED_COLUMNS[f] for f in NEEDED_COLUMNS if f not in mapping]
    if missing:
        raise ImportError_(N_("These columns were not found in row {row}: {columns}. "
                              "Check that the headings are in the right row."),
                           row=header_row, columns=", ".join(missing))

    already = conn.execute("SELECT COUNT(*) FROM kaizens WHERE imported = 1").fetchone()[0]
    if already and mode == "refuse":
        raise ImportError_(N_("{n} imported rows already exist. Use --replace to delete them and import again."),
                           n=already)

    cells = Lookup(conn, "cells", smart_title)
    pillars = Lookup(conn, "pillars", lambda s: re.sub(r"\s+", "", str(s)).upper())
    themes = Lookup(conn, "themes", smart_title)
    users = {}
    if supervisor:      # only the Supervisor and their own Employee logins - never people of other departments
        user_rows = conn.execute("SELECT id, emp_code, name FROM users WHERE active = 1 AND "
                                 "(id = ? OR (role = 'worker' AND supervisor_id = ?))", (submit_by, submit_by))
    else:
        user_rows = conn.execute("SELECT id, emp_code, name FROM users WHERE active = 1")
    for u in user_rows:
        users[norm(u["name"])] = (u["id"], u["name"])
        users[norm(u["emp_code"])] = (u["id"], u["name"])
    machine_names = {r[0].lower() for r in conn.execute("SELECT name FROM machines")}

    problems = []          # dicts: row, level, field, msg, params, value
    imported = skipped = duplicates = deleted = 0
    by_fy = {}
    today = date.today()
    now = now or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def report(r, level, field, msg, value="", **params):
        problems.append({"row": r, "level": level, "field": field, "msg": msg, "params": params,
                         "value": "" if value is None else str(value)})

    if mode == "replace" and already:
        conn.execute("DELETE FROM kaizens WHERE imported = 1")
        deleted = already
    seen = set()
    if mode == "add":
        for k in conn.execute("SELECT impl_date, cell_id, part_machine, idea FROM kaizens"):
            seen.add(_dup_key(k["impl_date"], k["cell_id"], k["part_machine"], k["idea"]))

    blank_run = 0
    for offset, row in enumerate(rows[header_row:], start=header_row + 1):
        def get(field):
            i = mapping.get(field)
            v = row[i] if i is not None and i < len(row) else None
            return v.strip() if isinstance(v, str) else v

        if all(v in (None, "") for v in row):
            blank_run += 1
            if blank_run >= 20:
                break
            continue
        blank_run = 0
        # Skip repeated header / total rows
        if norm(get("cell")) in ("celldepartment", "cell", "total", "grandtotal"):
            continue

        d = {}
        # --- dates
        impl = parse_any_date(get("impl_date"))
        mk = parse_month(get("month"))
        if impl is None and mk:
            impl = date(int(mk[:4]), int(mk[5:]), 1)
            report(offset, "WARNING", N_("Implementation Date"),
                   N_("Date missing/unreadable - set to 1st of the Month column. Please correct."), get("impl_date"))
        if impl is None:
            report(offset, "ERROR", N_("Implementation Date"), N_("No date and no month - row NOT imported."),
                   get("impl_date"))
            skipped += 1
            continue
        if impl > today:
            report(offset, "WARNING", N_("Implementation Date"), N_("Date is in the future - please check."), impl)
        if mk and mk != impl.strftime("%Y-%m"):
            report(offset, "INFO", N_("Month"), N_("Month column ({month}) differs from date; month taken from date."),
                   get("month"), month=mk)
        d["impl_date"], d["month_key"], d["fy"] = impl.isoformat(), impl.strftime("%Y-%m"), fy_of(impl)

        # --- cell
        raw_cell = get("cell")
        if supervisor:
            hit = None if raw_cell in (None, "") else (cells.find(raw_cell)
                                                        or cells.find_similar(raw_cell, CELL_SIMILARITY))
            if raw_cell in (None, ""):
                report(offset, "INFO", N_("Cell"), N_("Department is blank - set to your department."))
            elif hit is None or hit[0] != only_cell:
                report(offset, "ERROR", N_("Cell"),
                       N_("Not your department - row NOT imported (a Supervisor imports the own department only)."),
                       raw_cell)
                skipped += 1
                continue
            d["cell_id"] = only_cell
        elif raw_cell in (None, ""):
            d["cell_id"] = None
            report(offset, "WARNING", N_("Cell"), N_("Cell / Department is blank."))
        else:
            d["cell_id"], how = cells.get_or_add(raw_cell, similar_cutoff=CELL_SIMILARITY)
            if how == "added":
                report(offset, "INFO", N_("Cell"), N_("New cell added to master list: {name}"), raw_cell,
                       name=smart_title(raw_cell))
            elif how == "similar":
                report(offset, "INFO", N_("Cell"), N_("Spelling matched to existing cell '{name}' - check."),
                       raw_cell, name=cells.name_of(d["cell_id"]))

        # --- text fields (needed now for the duplicate check)
        for field, label in REQUIRED_TEXT.items():
            v = get(field)
            if isinstance(v, float) and v.is_integer():
                v = int(v)                                 # part numbers like 50103807.0
            d[field] = re.sub(r"[ \t]+", " ", str(v)).strip() if v not in (None, "") else ""
        d["part_machine"] = d["part_machine"][:200]

        if mode == "add":
            key = _dup_key(d["impl_date"], d["cell_id"], d["part_machine"], d["idea"])
            if key in seen:
                duplicates += 1
                report(offset, "INFO", N_("Kaizen Idea"), N_("Already in the portal - skipped."), d["idea"][:80])
                continue
            seen.add(key)

        for field, label in REQUIRED_TEXT.items():
            if not d[field]:
                report(offset, "WARNING", label, N_("{label} is blank."), label=label)
        if supervisor and d["part_machine"] and d["part_machine"].lower() not in machine_names:
            report(offset, "INFO", N_("Part / Machine"),
                   N_("Not in the Parts / Machines list - kept as typed. Admin can add it to the list."),
                   d["part_machine"])

        # --- pillar (only codes like JH / KK / PM are accepted; a person's name is not a pillar)
        raw_p = get("pillar")
        if raw_p in (None, ""):
            d["pillar_id"] = None
            report(offset, "WARNING", N_("Pillar"), N_("Pillar is blank."))
        elif supervisor and not pillars.find(raw_p):
            d["pillar_id"] = None
            report(offset, "WARNING", N_("Pillar"), N_("Pillar is not in the list - left blank. Set it in the portal."),
                   raw_p)
        elif not looks_like_pillar_code(raw_p) and not pillars.find(raw_p):
            d["pillar_id"] = None
            report(offset, "WARNING", N_("Pillar"),
                   N_("Not a pillar code (JH/KK/PM/QM/SHE/ET) - left blank. Set it in the portal."), raw_p)
        else:
            d["pillar_id"], how = pillars.get_or_add(raw_p)
            if how == "added":
                report(offset, "INFO", N_("Pillar"), N_("New pillar added to master list - check spelling."), raw_p)

        # --- theme (free text mapped to the Theme list by keyword)
        raw_t = get("theme")
        d["theme_other"] = None
        if raw_t in (None, ""):
            d["theme_id"] = None
            report(offset, "WARNING", N_("Theme"), N_("Kaizen theme is blank."))
        else:
            d["theme_id"], d["theme_other"], how = map_theme(raw_t, themes)
            if how == "keyword":
                report(offset, "INFO", N_("Theme"), N_("Mapped by keyword to '{name}'."), raw_t,
                       name=themes.name_of(d["theme_id"]))
            elif how == "other":
                report(offset, "INFO", N_("Theme"), N_("No matching theme - saved as 'Other' with the text."), raw_t)

        # --- P/Q/C/D/S/M
        pq, unknown = normalise_pqcdsm(get("pqcdsm"))
        d["pqcdsm"] = pq
        if not pq:
            report(offset, "WARNING", N_("P/Q/C/D/S/M"), N_("No valid P/Q/C/D/S/M letter."), get("pqcdsm"))
        elif unknown:
            report(offset, "INFO", N_("P/Q/C/D/S/M"), N_("Ignored: {letters}"), get("pqcdsm"),
                   letters=", ".join(unknown))

        # --- implemented by (first name = implementer, others = team)
        raw_by = str(get("implemented_by") or "").strip()
        names = [smart_title(n) for n in re.split(r",|&|\band\b|\n|;", raw_by, flags=re.I) if n.strip()]
        d["owner_id"], d["implemented_by"], d["team_members"] = None, names[0] if names else "", None
        if len(names) > 1:
            d["team_members"] = ", ".join(names[1:])
        if not names:
            report(offset, "WARNING", N_("Implemented By"), N_("Implemented by is blank."))
        else:
            hit = users.get(norm(names[0]))
            if hit:
                d["owner_id"], d["implemented_by"] = hit
            elif supervisor:
                report(offset, "INFO", N_("Implemented By"),
                       N_("Not one of your Employee logins - kept as text (not linked to a login)."), names[0])
            else:
                report(offset, "WARNING", N_("Implemented By"),
                       N_("Employee not found in user list - kept as text (not linked to a login)."), names[0])

        # --- numbers
        for field, label in (("hd_applicable", N_("HD Applicability")), ("hd_implemented", N_("HD Implementation"))):
            val, status = to_int(get(field))
            d[field] = max(val, 0)
            if status == "bad":
                report(offset, "WARNING", label, N_("Not a valid whole number - set to 0."), get(field))
            elif status == "partial":
                report(offset, "INFO", label, N_("Number taken from text: {n}"), get(field), n=val)
        if d["hd_implemented"] > d["hd_applicable"]:
            report(offset, "WARNING", N_("HD"), N_("HD implemented is more than HD applicability."),
                   f"{d['hd_implemented']} > {d['hd_applicable']}")
        for field, label in (("cost_incurred", N_("Cost Incurred")), ("cost_saved", N_("Cost Saved"))):
            val, ok = to_money(get(field))
            d[field] = val if ok else None
            if not ok:
                report(offset, "WARNING", label, N_("Not a valid amount - left blank."), get(field))

        # --- MP
        d["mp_worthy"] = yes_no(get("mp_worthy"), blank="No") or "No"
        if get("mp_worthy") not in (None, "") and yes_no(get("mp_worthy")) is None:
            report(offset, "INFO", N_("MP Worthy"), N_("Value not Yes/No - set to No."), get("mp_worthy"))
        d["mp_date"], d["mp_forwarded"] = None, None
        if d["mp_worthy"] == "Yes":
            mpd = parse_any_date(get("mp_date"))
            d["mp_date"] = mpd.isoformat() if mpd else None
            d["mp_forwarded"] = yes_no(get("mp_forwarded"), blank="No")
            if not mpd:
                report(offset, "WARNING", N_("MP Date"), N_("MP worthy = Yes but MP date missing."), get("mp_date"))

        legacy = get("legacy_no")
        d["legacy_no"] = (str(int(legacy)) if isinstance(legacy, float) and legacy.is_integer()
                          else str(legacy)) if legacy not in (None, "") else None
        if supervisor:      # a normal kaizen of the Supervisor, waiting for the HOD (then Admin)
            d.update(status="Submitted", imported=0, created_by=submit_by, created_at=now, updated_at=now,
                     updated_by=submit_by, submitted_at=now)
        else:
            d.update(status="Approved", imported=1, created_at=now, updated_at=now, approved_at=now,
                     remarks="Imported from Excel register")
        cols = ", ".join(d)
        cur = conn.execute(f"INSERT INTO kaizens ({cols}) VALUES ({', '.join('?' for _ in d)})", tuple(d.values()))
        if supervisor:
            new_ids.append(cur.lastrowid)
        imported += 1
        by_fy[d["fy"]] = by_fy.get(d["fy"], 0) + 1

    # Kaizen numbers for the new rows: per FY, in date order (after any existing numbers)
    if supervisor:
        marks = ", ".join("?" for _ in new_ids) or "NULL"
        new_rows, new_args = f"id IN ({marks})", tuple(new_ids)
    else:
        new_rows, new_args = "imported = 1", ()
    for fy, in conn.execute(f"SELECT DISTINCT fy FROM kaizens WHERE {new_rows} AND kaizen_no IS NULL",
                            new_args).fetchall():
        seq = conn.execute("SELECT IFNULL(MAX(no_seq), 0) FROM kaizens WHERE no_fy = ?", (fy,)).fetchone()[0]
        for (kid,) in conn.execute(f"SELECT id FROM kaizens WHERE {new_rows} AND kaizen_no IS NULL AND fy = ? "
                                   "ORDER BY impl_date, id", (*new_args, fy)).fetchall():
            seq += 1
            conn.execute("UPDATE kaizens SET no_fy = ?, no_seq = ?, kaizen_no = ? WHERE id = ?",
                         (fy, seq, f"KZ-{fy}-{seq:04d}", kid))

    # Part / machine names are chosen from a list: add any new name and link the rows.
    # A Supervisor's rows are only linked to names already in the list (nothing is added).
    if supervisor:
        conn.execute(f"UPDATE kaizens SET machine_id = (SELECT m.id FROM machines m WHERE m.name = "
                     f"kaizens.part_machine COLLATE NOCASE) WHERE {new_rows} AND machine_id IS NULL", new_args)
        new_machines = 0
    else:
        machines_before = conn.execute("SELECT COUNT(*) FROM machines").fetchone()[0]
        _seed_machines(conn)
        new_machines = conn.execute("SELECT COUNT(*) FROM machines").fetchone()[0] - machines_before

    counts = {lvl: sum(p["level"] == lvl for p in problems) for lvl in ("ERROR", "WARNING", "INFO")}
    return {
        "mode": mode, "imported": imported, "skipped": skipped, "duplicates": duplicates, "deleted": deleted,
        "already": already, "problems": problems, "counts": counts, "by_fy": dict(sorted(by_fy.items())),
        "columns": [(f, str(header[i]).strip()) for f, i in mapping.items()], "unmapped": unmapped,
        "new_cells": cells.added, "new_pillars": pillars.added, "new_machines": max(new_machines, 0),
        "submitted": supervisor,
    }


def run(conn, path, sheet_name=DEFAULT_SHEET, header_row=None, mode="add", only_cell=None, submit_by=None):
    """Read the file and import it on conn (no commit). Returns the result dict with the file details."""
    book = read_workbook(path, sheet_name, header_row)
    result = import_rows(conn, book["rows"], book["header_row"], mode=mode, only_cell=only_cell, submit_by=submit_by)
    result.update(sheet=book["sheet"], header_row=book["header_row"], notes=book["notes"], sheets=book["sheets"])
    return result


# ------------------------------------------------------------------ report
def _plain(msg, params):
    try:
        return msg.format(**params) if params else msg
    except (KeyError, IndexError, ValueError):
        return msg


def report_workbook(result, file_name, saved, tr=None):
    """
    Excel report: a Summary sheet and a 'Rows to check' sheet.
    tr(text, **params) translates; default is English.
    """
    tr = tr or _plain_tr
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    lines = [(tr("AFPL Kaizen Portal - import report"), ""), (tr("File"), file_name),
             (tr("Sheet"), result.get("sheet", "")),
             (tr("Run at"), datetime.now().strftime("%d-%m-%Y %H:%M")),
             (tr("Mode"), tr("Saved") if saved else tr("CHECK ONLY (not saved)")),
             (tr("Rows imported"), result["imported"]), (tr("Rows skipped (errors)"), result["skipped"]),
             (tr("Already in the portal (skipped)"), result["duplicates"]),
             (tr("Earlier imported rows deleted"), result["deleted"]),
             (tr("New cells added"), ", ".join(result["new_cells"]) or "-"),
             (tr("New pillars added"), ", ".join(result["new_pillars"]) or "-"),
             (tr("Columns used"), ", ".join(h for _f, h in result["columns"])),
             (tr("Columns not used"), ", ".join(result["unmapped"]) or "-")]
    for r in lines:
        ws.append(list(r))
    ws["A1"].font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 90

    ws2 = wb.create_sheet("Rows to check")
    ws2.append([tr("Excel row"), tr("Level"), tr("Field"), tr("Problem"), tr("Value in Excel")])
    for c in ws2[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
    fills = {"ERROR": "F8CBAD", "WARNING": "FFE699", "INFO": "DDEBF7"}
    order = ["ERROR", "WARNING", "INFO"]
    for p in sorted(result["problems"], key=lambda p: (p["row"], order.index(p["level"]))):
        ws2.append([p["row"], p["level"], tr(p["field"]), tr(p["msg"], **p["params"]), p["value"]])
        for c in ws2[ws2.max_row]:
            if isinstance(c.value, str) and c.value[:1] == "=":
                c.data_type = "s"                      # keep as text, never a formula
        ws2.cell(row=ws2.max_row, column=2).fill = PatternFill("solid", fgColor=fills[p["level"]])
    for col, w in zip("ABCDE", (10, 10, 22, 70, 40)):
        ws2.column_dimensions[col].width = w
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:E{max(ws2.max_row, 1)}"
    return wb


def _plain_tr(text, **params):
    return _plain(text, params)
