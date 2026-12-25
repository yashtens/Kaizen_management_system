"""
Reports & Download - only for users with download permission.
Every URL here is protected on the server (@download_required) and every
download is written to the Audit Log.
"""
from datetime import date

from flask import Blueprint, current_app, g, render_template, request, send_file

from ..db import query
from ..excel import summary_workbook
from ..export_worker import build_register
from ..helpers import audit, fmt_date, fy_label, fy_months, is_valid_fy, month_label
from ..i18n import _
from ..kaizen_service import KAIZEN_SELECT, build_filters, fy_choices, masters
from ..permissions import download_required, download_scope_cell
from .dashboard import dashboard_context, default_fy, parse_dashboard_filters
from .register import month_choices

bp = Blueprint("reports", __name__, url_prefix="/reports")

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _scope():
    """(cell_id or None, description) - HODs only get their own department."""
    cell = download_scope_cell(g.user)
    if cell is None:
        return None, _("All departments")
    name = query("SELECT name FROM cells WHERE id = ?", (cell,), one=True)
    return cell, _("Department: {name}", name=name["name"] if name else _("not set"))


@bp.route("/")
@download_required
def index():
    cell, scope_text = _scope()
    _w, _p, f = build_filters(request.args, g.user, force_cell=cell)
    return render_template("reports.html", f=f, scope_text=scope_text, locked_cell=cell,
                           fys=fy_choices(), months=month_choices(f["fy"]), default_fy=default_fy(),
                           fy_label=fy_label, month_label=month_label, **masters())


@bp.route("/register.xlsx")
@download_required
def register_xlsx():
    cell, scope_text = _scope()
    where, params, f = build_filters(request.args, g.user, force_cell=cell)
    rows = query(KAIZEN_SELECT + f" WHERE {where} ORDER BY k.impl_date, k.id", params)
    desc = [scope_text, _("Status: {status}", status=_(f["status"]))]
    if f["fy"]:
        desc.append(f"FY {fy_label(f['fy'])}")
    if f["month"]:
        desc.append(month_label(f["month"]))
    if f["date_from"] or f["date_to"]:
        desc.append(f"{fmt_date(f['date_from']) or '…'} – {fmt_date(f['date_to']) or '…'}")
    # big registers are built in a separate process, so other people's pages do not slow down meanwhile
    buf = build_register(rows, current_app.config["COMPANY_NAME"], " | ".join(desc), g.user["name"],
                         inprocess_max=current_app.config["EXPORT_INPROCESS_MAX_ROWS"], logger=current_app.logger)
    audit("download", "report", "register", {"report": "Kaizen register (Excel)",
                                             "filters": {k: v for k, v in f.items() if v}, "rows": len(rows)})
    return send_file(buf, mimetype=XLSX, as_attachment=True,
                     download_name=f"Kaizen_Register_{date.today():%Y%m%d}.xlsx")


@bp.route("/summary.xlsx")
@download_required
def summary_xlsx():
    cell, scope_text = _scope()
    fy = request.args.get("fy", "")
    fy = fy if is_valid_fy(fy) else default_fy()
    months = fy_months(fy)
    where, params = "k.status = 'Approved' AND k.month_key BETWEEN ? AND ?", [months[0], months[-1]]
    if cell is not None:
        where += " AND k.cell_id = ?"
        params.append(cell)

    dept_rows = query(f"""SELECT IFNULL(c.name, '(No cell)') AS name, k.month_key, COUNT(*) AS n
                          FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id
                          WHERE {where} GROUP BY name, k.month_key""", params)
    pillar_rows = query(f"""SELECT IFNULL(p.name, '(No pillar)') AS name, k.month_key, COUNT(*) AS n
                            FROM kaizens k LEFT JOIN pillars p ON p.id = k.pillar_id
                            WHERE {where} GROUP BY name, k.month_key""", params)
    hd = {r["month_key"]: r["hd"] for r in query(
        f"SELECT k.month_key, IFNULL(SUM(hd_implemented), 0) AS hd FROM kaizens k WHERE {where} "
        "GROUP BY k.month_key", params)}

    # Department list: all active departments (or only HOD's own), plus any with data
    if cell is None:
        dept_names = [r["name"] for r in query("SELECT name FROM cells WHERE active = 1 ORDER BY sort_order, name")]
    else:
        dept_names = [r["name"] for r in query("SELECT name FROM cells WHERE id = ?", (cell,))]
    dept_names += sorted({r["name"] for r in dept_rows} - set(dept_names))
    pillar_names = [r["name"] for r in query("SELECT name FROM pillars WHERE active = 1 ORDER BY sort_order, name")]
    pillar_names += sorted({r["name"] for r in pillar_rows} - set(pillar_names))
    # Plant targets only make sense for the whole plant
    targets = {} if cell is not None else {r["month_key"]: r["target"] for r in query(
        "SELECT month_key, target FROM monthly_targets WHERE month_key BETWEEN ? AND ?", (months[0], months[-1]))}

    buf = summary_workbook(current_app.config["COMPANY_NAME"], fy, months, dept_names,
                           {(r["name"], r["month_key"]): r["n"] for r in dept_rows}, pillar_names,
                           {(r["name"], r["month_key"]): r["n"] for r in pillar_rows},
                           hd, targets, scope_text, g.user["name"])
    audit("download", "report", "summary", {"report": "Department & pillar summary (Excel)",
                                            "fy": fy, "scope": scope_text})
    return send_file(buf, mimetype=XLSX, as_attachment=True,
                     download_name=f"Kaizen_Summary_FY{fy_label(fy)}.xlsx")


@bp.route("/dashboard-pdf")
@download_required
def dashboard_pdf():
    """Print-ready dashboard; the browser's 'Save as PDF' creates the PDF file."""
    f = parse_dashboard_filters(request.args)
    cell, scope_text = _scope()
    if cell is not None:
        f["cell"] = str(cell)
    audit("download", "report", "dashboard_pdf", {"report": "Dashboard PDF", "filters": f})
    return render_template("dashboard.html", print_mode=True, **dashboard_context(f))
