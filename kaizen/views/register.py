"""Kaizen Register: full searchable table with filters and pagination."""
import math

from flask import Blueprint, current_app, g, render_template, request

from ..db import query
from ..helpers import fy_label, fy_months, month_label, page_number
from ..kaizen_service import KAIZEN_SELECT, build_filters, fy_choices, masters
from ..permissions import login_required

bp = Blueprint("register", __name__)


def month_choices(fy):
    """Months for the Month filter: the chosen FY, or all months that have data."""
    if fy:
        return fy_months(fy)
    return [r["month_key"] for r in query(
        "SELECT DISTINCT month_key FROM kaizens WHERE month_key IS NOT NULL ORDER BY month_key DESC")]


# Columns the table can be sorted by: key in the link -> (SQL, first direction when clicked).
# Only these keys reach the SQL, so the sort cannot be used to inject anything.
SORTS = {
    "no": ("k.kaizen_no COLLATE NOCASE", "asc"),
    "date": ("k.impl_date", "desc"),
    "cell": ("cell_name COLLATE NOCASE", "asc"),
    "part": ("k.part_machine COLLATE NOCASE", "asc"),
    "pillar": ("pillar_name COLLATE NOCASE", "asc"),
    "theme": ("theme_display COLLATE NOCASE", "asc"),
    "by": ("k.implemented_by COLLATE NOCASE", "asc"),
    "hd": ("k.hd_implemented", "desc"),
    "mp": ("k.mp_worthy", "desc"),
    "saved": ("k.cost_saved", "desc"),
    "status": ("k.status", "asc"),
}
DEFAULT_SORT = ("date", "desc")


def sort_order(args):
    """(key, direction, ORDER BY sql) from ?sort=..&dir=.. – unknown values fall back to newest first."""
    key = args.get("sort", "")
    if key not in SORTS:
        key = DEFAULT_SORT[0]
    direction = args.get("dir", "")
    if direction not in ("asc", "desc"):
        direction = SORTS[key][1]
    nulls = "NULLS LAST"                     # empty values always at the bottom
    return key, direction, f"{SORTS[key][0]} {direction.upper()} {nulls}, k.id {direction.upper()}"


@bp.route("/register")
@login_required
def index():
    where, params, f = build_filters(request.args, g.user)
    sort, direction, order_sql = sort_order(request.args)
    page = page_number(request.args.get("page"))
    size = current_app.config["PAGE_SIZE"]
    total = query(f"SELECT COUNT(*) FROM kaizens k WHERE {where}", params, one=True)[0]
    pages = max(math.ceil(total / size), 1)
    page = min(page, pages)
    rows = query(KAIZEN_SELECT + f" WHERE {where} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                 params + [size, (page - 1) * size])
    args = {k: v for k, v in f.items() if v}      # for pagination links
    if (sort, direction) != DEFAULT_SORT:
        args.update(sort=sort, dir=direction)       # keep the sort when changing page
    return render_template("register.html", rows=rows, f=f, args=args, page=page, pages=pages,
                           total=total, fys=fy_choices(), months=month_choices(f["fy"]),
                           sort=sort, direction=direction, sorts={k: v[1] for k, v in SORTS.items()},
                           fy_label=fy_label, month_label=month_label, **masters())
