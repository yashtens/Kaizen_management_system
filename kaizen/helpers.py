"""
helpers.py - Small shared functions: financial year, months, text clean-up,
number parsing and the audit log writer.
"""
import json
import math
import re
from datetime import date, datetime

from flask import g, has_request_context, request

from .db import execute
from .i18n import _, month_name, weekday_name

MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
PQCDSM = ["P", "Q", "C", "D", "S", "M"]
PQCDSM_LABELS = {"P": "Productivity", "Q": "Quality", "C": "Cost",
                 "D": "Delivery", "S": "Safety", "M": "Morale"}
STATUSES = ["Draft", "Submitted", "Returned", "Approved"]
STATUS_COLOURS = {"Draft": "secondary", "Submitted": "warning",
                  "Returned": "danger", "Approved": "success"}


# ---------------------------------------------------------------- dates / FY
def today():
    return date.today()


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_date(value):
    """'2025-04-15' -> date, or None if empty/invalid."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def fy_of(d):
    """Financial year code of a date. 15-Apr-2025 -> '2526', 10-Feb-2026 -> '2526'."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def current_fy():
    return fy_of(today())


def fy_start_year(fy):
    return 2000 + int(fy[:2])


def fy_label(fy):
    """'2526' -> '2025-26'"""
    s = fy_start_year(fy)
    return f"{s}-{(s + 1) % 100:02d}"


def fy_months(fy):
    """All 12 month keys of a FY, April to March: ['2025-04', ..., '2026-03']."""
    s = fy_start_year(fy)
    return [f"{s}-{m:02d}" for m in range(4, 13)] + [f"{s + 1}-{m:02d}" for m in range(1, 4)]


def is_valid_fy(fy):
    return bool(fy) and bool(re.fullmatch(r"\d{4}", fy)) and \
        (int(fy[:2]) + 1) % 100 == int(fy[2:])


def month_key(d):
    return d.strftime("%Y-%m")


def current_month_key():
    return month_key(today())


def month_label(mk):
    """'2025-04' -> 'April 2025' (month name follows the chosen language)."""
    if not mk:
        return ""
    y, m = mk.split("-")
    return f"{month_name(int(m))} {y}"


def month_short(mk):
    """'2025-04' -> 'Apr-25' (month name follows the chosen language)."""
    y, m = mk.split("-")
    return f"{month_name(int(m), short=True)}-{y[2:]}"


def long_date(d):
    """date -> 'Monday, 15 April 2025' in the chosen language."""
    return f"{weekday_name(d.weekday())}, {d.day:02d} {month_name(d.month)} {d.year}"


# ---------------------------------------------------------------- labels
def role_label(role):
    """'hod' -> 'HOD / Dept. coordinator', translated."""
    from .permissions import ROLE_LABELS
    return _(ROLE_LABELS.get(role, role))


def status_label(status):
    """'Approved' -> 'स्वीकृत' when Hindi is on."""
    return _(status) if status else ""


def pq_label(letter):
    """'P' -> 'Productivity', translated."""
    return _(PQCDSM_LABELS.get(letter, letter))


def fmt_date(iso):
    """'2025-04-15' -> '15-04-2025' (Indian style)."""
    d = parse_date(iso) if isinstance(iso, str) else iso
    return d.strftime("%d-%m-%Y") if d else ""


# ---------------------------------------------------------------- text clean-up
_PQCDSM_WORDS = {
    "PRODUCTIVITY": "P", "PRODUCTION": "P", "QUALITY": "Q", "COST": "C",
    "DELIVERY": "D", "SAFETY": "S", "MORALE": "M", "MORAL": "M",
}


def normalise_pqcdsm(value):
    """
    Turn any way of writing P/Q/C/D/S/M into one standard form.
    'P/Q/C/D' -> 'P,Q,C,D'   'Q,P' -> 'P,Q'   'p, c' -> 'P,C'   'PQC' -> 'P,Q,C'
    Letters are kept in the standard order P,Q,C,D,S,M.
    Returns (normalised_text, list_of_unrecognised_parts).
    """
    if value is None:
        return "", []
    found, unknown = set(), []
    for token in re.split(r"[^A-Za-z]+", str(value).upper()):
        if not token:
            continue
        if token in _PQCDSM_WORDS:
            found.add(_PQCDSM_WORDS[token])
        elif all(ch in PQCDSM for ch in token):
            found.update(token)
        else:
            unknown.append(token)
    return ",".join(l for l in PQCDSM if l in found), unknown


# Words kept in capitals when tidying names ("CORE SHOP" -> "Core Shop", "HPDC" stays "HPDC")
ACRONYMS = {"HPDC", "LPDC", "GDC", "CNC", "VMC", "HMC", "QA", "QC", "PPC", "HR", "IT",
            "EHS", "TPM", "SHE", "NPD", "R&D", "JH", "KK", "PM", "QM", "ET", "OEE",
            "MP", "HD", "DM", "5S", "FG", "WIP", "RM", "SPM", "AFPL", "II", "III", "IV"}


def smart_title(text):
    text = re.sub(r"\s+", " ", (text or "").strip())

    def fix(m):
        w = m.group(0)
        return w.upper() if w.upper() in ACRONYMS else w.capitalize()

    return re.sub(r"[A-Za-z0-9&]+", fix, text)


def clean_text(value):
    return re.sub(r"[ \t]+", " ", str(value or "")).strip()


# ---------------------------------------------------------------- numbers
def to_id(value, allow_negative=False):
    """
    Safe id/whole number from a URL or form value: '12' -> 12.
    Anything else (blank, '²', 'abc', 20-digit numbers) -> None. Never raises.
    """
    s = str(value if value is not None else "").strip()
    pattern = r"-?\d{1,9}" if allow_negative else r"\d{1,9}"
    return int(s) if re.fullmatch(pattern, s, flags=re.ASCII) else None


def is_local_url(target):
    """
    True only for an address of this site, like /register?cell=3 - used before every redirect to an
    address that came from the browser ("next", "back"), so nobody can be sent to another website.
    Refused: //evil.com and /\\evil.com (browsers read both as another site), full addresses
    (http://...), and hidden characters such as tabs or line breaks, which browsers quietly remove.
    """
    if not target or not isinstance(target, str) or not target.startswith("/"):
        return False
    if target.startswith("//") or "\\" in target:
        return False
    return not any(ord(ch) < 33 or ord(ch) == 127 for ch in target)


def page_number(value, max_page=100000):
    """Page number from ?page= (1 if missing/invalid, capped)."""
    n = to_id(value)
    return min(max(n or 1, 1), max_page)


def parse_number(value, label, errors, key, integer=False, minimum=0, required=False):
    """
    Read a number from a form field. Adds a friendly message to `errors` if wrong.
    Empty -> None (or error if required).
    """
    raw = str(value if value is not None else "").replace(",", "").replace("₹", "").strip()
    if raw == "":
        if required:
            errors[key] = _("{field} is required.", field=label)
        return None
    try:
        num = float(raw)
        if not math.isfinite(num):
            raise ValueError
        if integer:
            if num != int(num):
                raise ValueError
            num = int(num)
    except (ValueError, OverflowError):
        errors[key] = (_("{field} must be a whole number.", field=label) if integer
                       else _("{field} must be a number.", field=label))
        return None
    if minimum is not None and num < minimum:
        errors[key] = _("{field} cannot be less than {min}.", field=label, min=minimum)
        return None
    if abs(num) > MAX_NUMBER:
        errors[key] = _("{field} is too large.", field=label)
        return None
    return num


MAX_NUMBER = 1e12     # ₹ 1 lakh crore - anything bigger is a typing mistake


def fmt_inr(value):
    """12345678 -> '1,23,45,678' (Indian digit grouping)."""
    if value is None or value == "":
        return ""
    try:
        value = round(float(value))
    except (ValueError, OverflowError):      # bad or infinite value in old data
        return ""
    neg, s = value < 0, str(abs(int(value)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return ("-" if neg else "") + s


# ---------------------------------------------------------------- audit log
def audit(action, entity="", entity_id=None, details=None, user=None, commit=True):
    """
    Write one line to the audit log.
    details: any dict, e.g. {"status": ["Submitted", "Approved"]} (old -> new)
    """
    u = user if user is not None else (g.get("user") if has_request_context() else None)
    ip = request.remote_addr if has_request_context() else "script"
    execute(
        "INSERT INTO audit_log(ts, user_id, emp_code, user_name, action, entity, entity_id, details, ip) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (now_str(), u["id"] if u else None, u["emp_code"] if u else None,
         u["name"] if u else None, action, entity,
         str(entity_id) if entity_id is not None else None,
         json.dumps(details, ensure_ascii=False, default=str) if details else None, ip),
        commit=commit,
    )


def diff(old, new):
    """Compare an old row/dict with new values -> {field: [old, new]} for changed fields."""
    changes = {}
    for key, new_val in new.items():
        old_val = old[key] if key in old.keys() else None
        if _norm(old_val) != _norm(new_val):
            changes[key] = [old_val, new_val]
    return changes


def _norm(v):
    if v is None or v == "":
        return None
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


# ---------------------------------------------------------------- voice typing
VOICE_TYPING_KEY = "voice_typing"


def voice_typing_on():
    """
    True when the microphone buttons (speak instead of typing) are shown on the
    kaizen form. On unless an admin switched it off in Settings → Language.
    Read once per request.
    """
    from .db import get_setting
    if "voice_typing_on" not in g:
        g.voice_typing_on = (get_setting(VOICE_TYPING_KEY, "1") or "1") != "0"
    return g.voice_typing_on
