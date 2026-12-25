"""Home page (personal workspace): greeting, tasks needing attention, my numbers
(Admin: plant numbers), approved kaizens per month this FY, recent submissions,
latest approved kaizens in the plant and this month's top departments."""
from datetime import date

from flask import Blueprint, g, render_template

from ..db import query
from ..helpers import current_fy, current_month_key, fy_label, fy_months, month_label
from ..i18n import month_name
from ..kaizen_service import KAIZEN_SELECT
from ..permissions import is_manager, is_worker, login_required

bp = Blueprint("home", __name__)


@bp.route("/")
@login_required
def index():
    u, mk = g.user, current_month_key()
    fy = current_fy()
    months = fy_months(fy)
    mine = "(owner_id = ? OR created_by = ?)"
    me = (u["id"], u["id"])

    def one(sql, args=()):
        return query(sql, args, one=True)[0]

    my_month = one(f"SELECT COUNT(*) FROM kaizens WHERE {mine} AND status <> 'Draft' AND month_key = ?", (*me, mk))
    my_fy_approved = one(f"SELECT COUNT(*) FROM kaizens WHERE {mine} AND status = 'Approved' "
                         "AND month_key BETWEEN ? AND ?", (*me, months[0], months[-1]))
    my_saved = one(f"SELECT IFNULL(SUM(cost_saved), 0) FROM kaizens WHERE {mine} AND status = 'Approved' "
                   "AND month_key BETWEEN ? AND ?", (*me, months[0], months[-1]))
    dept_month = 0
    if u["cell_id"]:
        dept_month = one("SELECT COUNT(*) FROM kaizens WHERE cell_id = ? AND status <> 'Draft' AND month_key = ?",
                         (u["cell_id"], mk))
    plant_month = one("SELECT COUNT(*) FROM kaizens WHERE status = 'Approved' AND month_key = ?", (mk,))
    returned = one(f"SELECT COUNT(*) FROM kaizens WHERE {mine} AND status = 'Returned'", me)
    drafts = one(f"SELECT COUNT(*) FROM kaizens WHERE {mine} AND status = 'Draft'", me)
    submitted = one(f"SELECT COUNT(*) FROM kaizens WHERE {mine} AND status = 'Submitted'", me)

    if is_worker(u):
        # Employee login: own kaizens only - no plant, department or other people's numbers.
        recent = query(KAIZEN_SELECT + " WHERE (k.owner_id = ? OR k.created_by = ?) "
                       "ORDER BY IFNULL(k.updated_at, k.created_at) DESC, k.id DESC LIMIT 8", me)
        return render_template("home_employee.html", my_month=my_month, my_fy_approved=my_fy_approved,
                               my_saved=my_saved, returned=returned, drafts=drafts, submitted=submitted,
                               recent=recent, month_key=mk, fy_text=fy_label(fy), today=date.today())
    # Admin looks after the whole plant: show the register totals till now instead of personal numbers.
    # Counted like the Register (approved, all years), so the numbers match it.
    plant = None
    if is_manager(u):
        # all totals in ONE pass over the register (was 9 separate counts)
        t = query("SELECT COUNT(*) AS approved, IFNULL(SUM(month_key BETWEEN :f AND :t), 0) AS approved_fy, "
                  "IFNULL(SUM(hd_implemented), 0) AS hd, IFNULL(SUM(hd_applicable), 0) AS hd_app, "
                  "IFNULL(SUM(CASE WHEN month_key BETWEEN :f AND :t THEN hd_implemented END), 0) AS hd_fy, "
                  "IFNULL(SUM(cost_saved), 0) AS saved, "
                  "IFNULL(SUM(CASE WHEN month_key BETWEEN :f AND :t THEN cost_saved END), 0) AS saved_fy "
                  "FROM kaizens WHERE status = 'Approved'", {"f": months[0], "t": months[-1]}, one=True)
        plant = dict(t)
        plant["waiting"] = one("SELECT COUNT(*) FROM kaizens WHERE status = 'Submitted'")
        plant["returned"] = one("SELECT COUNT(*) FROM kaizens WHERE status = 'Returned'")
        plant["hd_rate"] = round(plant["hd"] * 100 / plant["hd_app"]) if plant["hd_app"] else None

    # Approved kaizens per month of this FY: the whole plant for Admin, the own department for a HOD.
    dept_only = not is_manager(u) and bool(u["cell_id"])
    scope_sql, scope_args = (" AND cell_id = ?", (u["cell_id"],)) if dept_only else ("", ())
    counts = {r["month_key"]: r["n"] for r in query(
        "SELECT month_key, COUNT(*) AS n FROM kaizens WHERE status = 'Approved' AND month_key BETWEEN ? AND ?"
        + scope_sql + " GROUP BY month_key", (months[0], months[-1], *scope_args))}
    trend = [{"mk": m, "short": month_name(int(m[5:]), short=True), "label": month_label(m), "n": counts.get(m, 0)}
             for m in months]

    # Recent submissions (not drafts), newest first: all for Admin; own department or own entries for a HOD.
    order = " ORDER BY IFNULL(k.submitted_at, k.created_at) DESC, k.id DESC LIMIT 8"
    if is_manager(u):
        recent = query(KAIZEN_SELECT + " WHERE k.status <> 'Draft'" + order)
    else:
        recent = query(KAIZEN_SELECT + " WHERE k.status <> 'Draft' AND (k.cell_id = ? OR k.created_by = ? "
                       "OR k.owner_id = ?)" + order, (u["cell_id"] or -1, *me))

    # Latest approved kaizens in the plant (for HODs; Admin already sees them in Recent submissions)
    latest = [] if is_manager(u) else query(
        KAIZEN_SELECT + " WHERE k.status = 'Approved' "
        "ORDER BY IFNULL(k.approved_at, k.created_at) DESC, k.id DESC LIMIT 6")
    top_depts = query("SELECT IFNULL(c.name, '(No cell)') AS name, COUNT(*) AS n FROM kaizens k "
                      "LEFT JOIN cells c ON c.id = k.cell_id WHERE k.status = 'Approved' AND k.month_key = ? "
                      "GROUP BY k.cell_id ORDER BY n DESC, name LIMIT 5", (mk,))
    return render_template("home.html", my_month=my_month, dept_month=dept_month, my_fy_approved=my_fy_approved,
                           my_saved=my_saved, plant_month=plant_month, returned=returned, drafts=drafts,
                           submitted=submitted, plant=plant, latest=latest, top_depts=top_depts, month_key=mk,
                           trend=trend, dept_only=dept_only, recent=recent,
                           fy_text=fy_label(fy), today=date.today())
