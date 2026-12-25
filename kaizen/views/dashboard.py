"""
Dashboard (data visualisation), Power BI style.

- Every number is calculated live from the register (no manual summary tables).
- The page loads all visuals from /dashboard/data as one JSON document.
- "Real time": the page asks /dashboard/version every few seconds. That answer is a
  tiny fingerprint of the data; when it changes (a kaizen submitted, approved, edited,
  deleted, a target or master list changed) the page reloads the numbers at once.
- Cross-filtering: clicking a chart sets one of the filters below, and every visual
  is recalculated with it.
"""
import hashlib
import statistics
import threading
import time

from flask import Blueprint, current_app, g, jsonify, render_template, request

from ..db import get_setting, query
from ..helpers import (PQCDSM, PQCDSM_LABELS, clean_text, current_fy, current_month_key, fy_label,
                       fy_months, is_valid_fy, month_label, month_short, now_str, to_id)
from ..i18n import _
from ..kaizen_service import fy_choices, masters
from ..permissions import login_required

bp = Blueprint("dashboard", __name__)

MAX_STACK_SERIES = 7   # more departments than this are grouped as "Other" (keeps colours readable)
TOP_N = 10

# Before/after metrics: (column suffix, label, True if a HIGHER value is better)
IMPROVEMENT_METRICS = [("prod_hr", "Prod/Hr", True), ("setup_min", "Set-up time", False),
                       ("toolchange_min", "Tool change time", False), ("ppm", "PPM (rejection)", False),
                       ("cost", "Cost", False)]
AGE_BUCKETS = [("0–3 days", 0, 3), ("4–7 days", 4, 7), ("8–15 days", 8, 15),
               ("16–30 days", 16, 30), ("Over 30 days", 31, None)]


def default_fy():
    fy = get_setting("default_fy")
    return fy if is_valid_fy(fy or "") else current_fy()


def parse_dashboard_filters(args):
    fy = args.get("fy", "")
    fy = fy if is_valid_fy(fy) else default_fy()
    months = fy_months(fy)
    m_from = args.get("from") if args.get("from") in months else months[0]
    m_to = args.get("to") if args.get("to") in months else months[-1]
    if m_from > m_to:
        m_from, m_to = m_to, m_from
    cell, pillar, theme = to_id(args.get("cell")), to_id(args.get("pillar")), to_id(args.get("theme"))
    letter = args.get("letter", "")
    return {"fy": fy, "from": m_from, "to": m_to,
            "cell": str(cell) if cell is not None else "",
            "pillar": str(pillar) if pillar is not None else "",
            "theme": str(theme) if theme is not None else "",
            "letter": letter if letter in PQCDSM else "",
            "who": clean_text(args.get("who"))[:80]}


def _filter_sql(f):
    """WHERE part for every filter except the month range."""
    sql, params = "", []
    for key, col in (("cell", "k.cell_id"), ("pillar", "k.pillar_id"), ("theme", "k.theme_id")):
        if f[key]:
            sql += f" AND {col} = ?"
            params.append(int(f[key]))
    if f["letter"]:
        sql += " AND instr(k.pqcdsm, ?) > 0"
        params.append(f["letter"])
    if f["who"]:
        sql += " AND TRIM(k.implemented_by) = ? COLLATE NOCASE"
        params.append(f["who"])
    return sql, params


def _shift_year(month_key, years=-1):
    y, m = month_key.split("-")
    return f"{int(y) + years:04d}-{m}"


def data_signature():
    """Small fingerprint of everything the dashboard shows. Changes whenever data changes."""
    k = query("SELECT COUNT(*), IFNULL(MAX(id), 0), IFNULL(MAX(updated_at), ''), IFNULL(MAX(approved_at), ''), "
              "IFNULL(MAX(created_at), ''), IFNULL(SUM(status = 'Approved'), 0), IFNULL(SUM(status = 'Submitted'), 0) "
              "FROM kaizens", one=True)
    t = query("SELECT IFNULL(group_concat(month_key || ':' || target), '') FROM monthly_targets", one=True)
    m = query("SELECT IFNULL(group_concat(x, '|'), '') FROM ("
              "SELECT 'c' || id || name || active || sort_order AS x FROM cells UNION ALL "
              "SELECT 'p' || id || name || active || sort_order FROM pillars UNION ALL "
              "SELECT 't' || id || name || active || sort_order FROM themes)", one=True)
    raw = "#".join(str(v) for v in (*tuple(k), t[0], m[0], current_month_key()))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def build_dashboard_data(f):
    """Return every visual's numbers as one JSON-ready dict."""
    sel_months = [m for m in fy_months(f["fy"]) if f["from"] <= m <= f["to"]]
    labels = [month_short(m) for m in sel_months]
    extra, extra_params = _filter_sql(f)
    base = "k.month_key BETWEEN ? AND ?" + extra
    base_params = [f["from"], f["to"]] + extra_params
    appr = base + " AND k.status = 'Approved'"

    def q(sql, params=None):
        return query(sql, base_params if params is None else params)

    def zeros():
        return [0] * len(sel_months)

    # ------------------------------------------------------------ KPI cards
    kpi = dict(q(f"""SELECT COUNT(*) AS total, IFNULL(SUM(hd_applicable), 0) AS hd_app,
                    IFNULL(SUM(hd_implemented), 0) AS hd_impl,
                    IFNULL(SUM(mp_worthy = 'Yes'), 0) AS mp,
                    IFNULL(SUM(mp_worthy = 'Yes' AND mp_forwarded = 'Yes'), 0) AS mp_fwd,
                    IFNULL(SUM(cost_saved), 0) AS saved, IFNULL(SUM(cost_incurred), 0) AS incurred,
                    COUNT(DISTINCT CASE WHEN TRIM(implemented_by) <> '' THEN lower(TRIM(implemented_by)) END)
                        AS implementers
                    FROM kaizens k WHERE {appr}""")[0])
    kpi["avg_days"] = _avg_days(q(
        f"SELECT julianday(approved_at) - julianday(submitted_at) AS d FROM kaizens k "
        f"WHERE {appr} AND k.imported = 0 AND submitted_at IS NOT NULL AND approved_at >= submitted_at"))
    cur = current_month_key()
    kpi["this_month"] = query(f"SELECT COUNT(*) FROM kaizens k WHERE k.status = 'Approved' "
                              f"AND k.month_key = ?{extra}", [cur] + extra_params)[0][0]
    kpi["this_month_label"] = month_label(cur)
    kpi["this_month_target"] = None if extra else (
        query("SELECT target FROM monthly_targets WHERE month_key = ?", [cur], one=True) or {"target": None})["target"] or None
    kpi["prev_total"] = query(f"SELECT COUNT(*) FROM kaizens k WHERE k.status = 'Approved' "
                              f"AND k.month_key BETWEEN ? AND ?{extra}",
                              [_shift_year(f["from"]), _shift_year(f["to"])] + extra_params)[0][0]
    kpi["prev_label"] = fy_label(f"{(int(f['fy'][:2]) - 1) % 100:02d}{int(f['fy'][:2]):02d}")
    open_rows = {r["status"]: r["n"] for r in query(
        f"SELECT k.status, COUNT(*) AS n FROM kaizens k WHERE k.status IN ('Submitted', 'Returned'){extra} "
        "GROUP BY k.status", extra_params)}
    kpi["pending"], kpi["returned"] = open_rows.get("Submitted", 0), open_rows.get("Returned", 0)

    # ------------------------------------------------------------ month x department (stacked)
    cell_rows = q(f"""SELECT k.month_key, k.cell_id AS id, IFNULL(c.name, '(No cell)') AS name,
                      IFNULL(c.sort_order, 9999) AS so, COUNT(*) AS n,
                      IFNULL(SUM(hd_applicable), 0) AS hd_app, IFNULL(SUM(hd_implemented), 0) AS hd_impl,
                      IFNULL(SUM(mp_worthy = 'Yes'), 0) AS mp, IFNULL(SUM(cost_saved), 0) AS saved,
                      IFNULL(SUM(cost_incurred), 0) AS incurred
                      FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id
                      WHERE {appr} GROUP BY k.month_key, k.cell_id""")
    depts = {}                                  # name -> totals (used by several visuals)
    for r in cell_rows:
        d = depts.setdefault(r["name"], {"id": r["id"], "so": r["so"], "n": 0, "hd_app": 0, "hd_impl": 0,
                                         "mp": 0, "saved": 0, "incurred": 0, "months": zeros()})
        for key in ("n", "hd_app", "hd_impl", "mp", "saved", "incurred"):
            d[key] += r[key]
        d["months"][sel_months.index(r["month_key"])] += r["n"]
    ranked = sorted(depts, key=lambda n: -depts[n]["n"])
    keep = ranked if len(ranked) <= MAX_STACK_SERIES + 1 else ranked[:MAX_STACK_SERIES]
    keep = sorted(keep, key=lambda n: (depts[n]["so"], n))      # stable colour order = master order
    by_dept = [{"name": n, "id": depts[n]["id"], "data": list(depts[n]["months"])} for n in keep]
    if len(keep) < len(ranked):
        other = zeros()
        for n in ranked:
            if n not in keep:
                other = [a + b for a, b in zip(other, depts[n]["months"])]
        by_dept.append({"name": _("Other"), "id": None, "data": other})

    # Per-department implementers and approval days (scorecard)
    dept_people = {r["name"]: r["p"] for r in q(
        f"""SELECT IFNULL(c.name, '(No cell)') AS name,
            COUNT(DISTINCT CASE WHEN TRIM(implemented_by) <> '' THEN lower(TRIM(implemented_by)) END) AS p
            FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id WHERE {appr} GROUP BY k.cell_id""")}
    dept_days = {}
    for r in q(f"""SELECT IFNULL(c.name, '(No cell)') AS name,
                   julianday(approved_at) - julianday(submitted_at) AS d
                   FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id
                   WHERE {appr} AND k.imported = 0 AND submitted_at IS NOT NULL AND approved_at >= submitted_at"""):
        dept_days.setdefault(r["name"], []).append(r)
    by_master = sorted(depts, key=lambda n: (depts[n]["so"], n))
    scorecard = [{"name": n, "id": depts[n]["id"], "kaizens": depts[n]["n"], "hd_app": depts[n]["hd_app"],
                  "hd_impl": depts[n]["hd_impl"], "mp": depts[n]["mp"], "saved": depts[n]["saved"],
                  "incurred": depts[n]["incurred"], "implementers": dept_people.get(n, 0),
                  "avg_days": _avg_days(dept_days.get(n, []))} for n in by_master]

    # ------------------------------------------------------------ month x pillar (stacked) + share
    pillar_rows = q(f"""SELECT k.month_key, k.pillar_id AS id, IFNULL(p.name, '(No pillar)') AS name,
                        IFNULL(p.sort_order, 9999) AS so, COUNT(*) AS n
                        FROM kaizens k LEFT JOIN pillars p ON p.id = k.pillar_id
                        WHERE {appr} GROUP BY k.month_key, k.pillar_id ORDER BY so, name""")
    pillars = {p["name"]: {"id": p["id"], "data": zeros()} for p in query(
        "SELECT id, name FROM pillars WHERE active = 1 ORDER BY sort_order, name")}
    for r in pillar_rows:
        name = _("(No pillar)") if r["id"] is None else r["name"]
        pillars.setdefault(name, {"id": r["id"], "data": zeros()})
        pillars[name]["data"][sel_months.index(r["month_key"])] += r["n"]

    # ------------------------------------------------------------ department x pillar (overview page)
    # Bars: the top departments split by pillar. Treemap: every department, tiles per pillar.
    # Pillars keep master order, so they get the same colour as in every other pillar visual.
    pillar_names = list(pillars)
    dp = {}
    for r in q(f"""SELECT IFNULL(c.name, '(No cell)') AS dept, k.pillar_id AS pid,
                   IFNULL(p.name, '(No pillar)') AS pname, COUNT(*) AS n
                   FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id LEFT JOIN pillars p ON p.id = k.pillar_id
                   WHERE {appr} GROUP BY k.cell_id, k.pillar_id"""):
        pname = _("(No pillar)") if r["pid"] is None else r["pname"]
        if pname not in pillar_names:
            pillar_names.append(pname)
        dp.setdefault(r["dept"], {})[pname] = r["n"]
    pillar_ids = [pillars[n]["id"] if n in pillars else None for n in pillar_names]
    top_depts = ranked[:TOP_N]
    dept_pillar = {"labels": top_depts, "ids": [depts[n]["id"] for n in top_depts],
                   "series": [{"name": pn, "id": pillar_ids[i],
                               "data": [dp.get(d, {}).get(pn, 0) for d in top_depts]}
                              for i, pn in enumerate(pillar_names)]}
    dept_tree = [{"name": d, "id": depts[d]["id"], "n": depts[d]["n"],
                  "children": [{"name": pn, "id": pillar_ids[i], "n": dp.get(d, {}).get(pn, 0)}
                               for i, pn in enumerate(pillar_names) if dp.get(d, {}).get(pn, 0)]}
                 for d in ranked]

    # Cost saved share by department: the biggest few + "Other" (keeps the donut readable)
    saved_rank = sorted((n for n in depts if depts[n]["saved"] > 0), key=lambda n: -depts[n]["saved"])
    share_keep = saved_rank if len(saved_rank) <= MAX_STACK_SERIES + 1 else saved_rank[:MAX_STACK_SERIES]
    cost_share = {"labels": list(share_keep), "ids": [depts[n]["id"] for n in share_keep],
                  "series": [{"name": _("Cost saved / year (₹)"), "data": [depts[n]["saved"] for n in share_keep]}]}
    if len(share_keep) < len(saved_rank):
        cost_share["labels"].append(_("Other"))
        cost_share["ids"].append(None)
        cost_share["series"][0]["data"].append(sum(depts[n]["saved"] for n in saved_rank[len(share_keep):]))

    # ------------------------------------------------------------ Kaizen + HD vs target, cumulative
    month_rows = {r["month_key"]: r for r in q(
        f"""SELECT k.month_key, COUNT(*) AS n, IFNULL(SUM(hd_implemented), 0) AS hd,
            IFNULL(SUM(cost_incurred), 0) AS incurred, IFNULL(SUM(cost_saved), 0) AS saved
            FROM kaizens k WHERE {appr} GROUP BY k.month_key""")}
    targets = {r["month_key"]: r["target"] for r in query(
        "SELECT month_key, target FROM monthly_targets WHERE month_key BETWEEN ? AND ?", [f["from"], f["to"]])}
    kz = [month_rows[m]["n"] if m in month_rows else 0 for m in sel_months]
    hd = [month_rows[m]["hd"] if m in month_rows else 0 for m in sel_months]
    # Targets are set for the whole plant. With a department / pillar / theme / letter / person
    # filter the comparison would be wrong, so the target is hidden instead.
    target_hidden = bool(extra)
    tgt = [None if target_hidden else (targets.get(m) or None) for m in sel_months]
    pct = [round((kz[i] + hd[i]) * 100 / tgt[i]) if tgt[i] else None for i in range(len(sel_months))]
    future = [m > cur for m in sel_months]       # months that have not happened yet: no actual value
    cum_actual, cum_target, run_a, run_t = [], [], 0, 0
    for i in range(len(sel_months)):
        run_a += kz[i] + hd[i]
        run_t += tgt[i] or 0
        cum_actual.append(None if future[i] else run_a)
        cum_target.append(run_t if any(tgt[:i + 1]) else None)
    target_sum = sum(t or 0 for t in tgt)
    kpi["target_sum"] = target_sum
    kpi["achieved_pct"] = round((kpi["total"] + kpi["hd_impl"]) * 100 / target_sum) if target_sum else None
    # "Are we on track?" compares with the target of the months that have already started (not the whole year)
    target_to_date = sum(t or 0 for i, t in enumerate(tgt) if not future[i])
    kpi["target_to_date"] = target_to_date
    kpi["to_date_pct"] = round((kpi["total"] + kpi["hd_impl"]) * 100 / target_to_date) if target_to_date else None
    kpi["target_hidden"] = target_hidden

    # ------------------------------------------------------------ HD by department
    hd_rows = [n for n in sorted(depts, key=lambda n: -depts[n]["hd_app"]) if depts[n]["hd_app"] > 0]

    # ------------------------------------------------------------ P/Q/C/D/S/M letters
    letter_sql = ", ".join(f"IFNULL(SUM(instr(k.pqcdsm, '{l}') > 0), 0) AS {l}" for l in PQCDSM)
    letters = q(f"SELECT {letter_sql} FROM kaizens k WHERE {appr}")[0]

    # ------------------------------------------------------------ themes, implementers, status
    themes = q(f"""SELECT k.theme_id AS id, IFNULL(t.name, '(No theme)') AS name, COUNT(*) AS n FROM kaizens k
                   LEFT JOIN themes t ON t.id = k.theme_id WHERE {appr}
                   GROUP BY k.theme_id ORDER BY n DESC LIMIT {TOP_N}""")
    people = q(f"""SELECT TRIM(k.implemented_by) AS name, COUNT(*) AS n FROM kaizens k
                   WHERE {appr} AND TRIM(k.implemented_by) <> '' GROUP BY TRIM(k.implemented_by) COLLATE NOCASE
                   ORDER BY n DESC LIMIT {TOP_N}""")
    status_rows = {r["status"]: r["n"] for r in q(
        f"SELECT k.status, COUNT(*) AS n FROM kaizens k WHERE {base} AND k.status <> 'Draft' GROUP BY k.status")}

    # ------------------------------------------------------------ savings by department
    cost_dept = sorted((n for n in depts if depts[n]["saved"] > 0), key=lambda n: -depts[n]["saved"])[:TOP_N]

    # ------------------------------------------------------------ before / after improvement (median %)
    cols = ", ".join(f"before_{c}, after_{c}" for c, _lbl, _hb in IMPROVEMENT_METRICS)
    pairs = q(f"SELECT {cols} FROM kaizens k WHERE {appr}")
    imp_labels, imp_values, imp_counts = [], [], []
    for col, label, higher_better in IMPROVEMENT_METRICS:
        changes = []
        for r in pairs:
            b, a = r[f"before_{col}"], r[f"after_{col}"]
            if b is not None and a is not None and b > 0:
                changes.append((a - b) * 100 / b if higher_better else (b - a) * 100 / b)
        if changes:
            imp_labels.append(f"{_(label)} ({len(changes)})")
            imp_values.append(round(statistics.median(changes), 1))
            imp_counts.append(len(changes))

    # ------------------------------------------------------------ MP funnel
    mp_funnel = [kpi["total"], kpi["mp"], kpi["mp_fwd"]]

    # ------------------------------------------------------------ pending approval ageing (open now)
    ages = query(f"""SELECT CAST(julianday('now', 'localtime') - julianday(IFNULL(k.submitted_at, k.created_at))
                     AS INTEGER) AS d FROM kaizens k WHERE k.status = 'Submitted'{extra}""", extra_params)
    age_counts = [0] * len(AGE_BUCKETS)
    for r in ages:
        days = max(r["d"] or 0, 0)
        for i, (_bucket, lo, hi) in enumerate(AGE_BUCKETS):
            if days >= lo and (hi is None or days <= hi):
                age_counts[i] += 1
                break

    # ------------------------------------------------------------ approval turnaround per month
    turn = {}
    for r in q(f"""SELECT k.month_key, julianday(approved_at) - julianday(submitted_at) AS d FROM kaizens k
                   WHERE {appr} AND k.imported = 0 AND submitted_at IS NOT NULL AND approved_at >= submitted_at"""):
        turn.setdefault(r["month_key"], []).append(r)
    turnaround = [_avg_days(turn.get(m, [])) for m in sel_months]

    # ------------------------------------------------------------ latest approved kaizens (live feed)
    latest = [dict(r) for r in q(
        f"""SELECT k.id, IFNULL(k.kaizen_no, k.legacy_no) AS no, IFNULL(c.name, '') AS cell,
            substr(k.idea, 1, 140) AS idea, k.implemented_by AS who, k.impl_date, k.cost_saved,
            IFNULL(k.approved_at, k.created_at) AS at
            FROM kaizens k LEFT JOIN cells c ON c.id = k.cell_id WHERE {appr}
            ORDER BY IFNULL(k.approved_at, k.created_at) DESC, k.id DESC LIMIT 10""")]

    return {
        "filters": f, "fy_label": fy_label(f["fy"]),
        "period": _("{start} to {end}", start=month_label(f["from"]), end=month_label(f["to"])),
        "months": sel_months, "as_of": now_str(), "version": data_signature(),
        "kpi": kpi,
        "charts": {
            "target": {"labels": labels, "series": [{"name": _("Kaizens"), "data": kz},
                                                    {"name": _("HD implemented"), "data": hd}],
                       "target": tgt, "pct": pct},
            "cumulative": {"labels": labels, "series": [{"name": _("Kaizen + HD (cumulative)"), "data": cum_actual},
                                                        {"name": _("Target (cumulative)"), "data": cum_target}]},
            "by_dept": {"labels": labels, "series": by_dept},
            "by_pillar": {"labels": labels, "series": [{"name": n, "id": v["id"], "data": v["data"]}
                                                       for n, v in pillars.items()]},
            "pillar_trend": {"labels": labels, "series": [{"name": n, "id": v["id"], "data": v["data"]}
                                                          for n, v in pillars.items()]},
            "dept_pillar": dept_pillar,
            "cost_share": cost_share,
            "pillar_share": {"labels": list(pillars), "ids": [v["id"] for v in pillars.values()],
                             "series": [{"name": _("Kaizens"), "data": [sum(v["data"]) for v in pillars.values()]}]},
            "dept_total": {"labels": ranked, "ids": [depts[n]["id"] for n in ranked],
                           "series": [{"name": _("Kaizens"), "data": [depts[n]["n"] for n in ranked]}]},
            "hd_dept": {"labels": hd_rows, "ids": [depts[n]["id"] for n in hd_rows],
                        "series": [{"name": _("HD applicable"), "data": [depts[n]["hd_app"] for n in hd_rows]},
                                   {"name": _("HD implemented"), "data": [depts[n]["hd_impl"] for n in hd_rows]}]},
            "pqcdsm": {"labels": [f"{l} - {_(PQCDSM_LABELS[l])}" for l in PQCDSM], "ids": list(PQCDSM),
                       "series": [{"name": _("Kaizens"), "data": [letters[l] for l in PQCDSM]}]},
            "themes": {"labels": [_("(No theme)") if r["id"] is None else r["name"] for r in themes],
                       "ids": [r["id"] for r in themes],
                       "series": [{"name": _("Kaizens"), "data": [r["n"] for r in themes]}]},
            "people": {"labels": [r["name"] for r in people], "ids": [r["name"] for r in people],
                       "series": [{"name": _("Kaizens"), "data": [r["n"] for r in people]}]},
            "cost": {"labels": labels,
                     "series": [{"name": _("Cost incurred (₹)"),
                                 "data": [None if future[i] else (month_rows[m]["incurred"] if m in month_rows else 0)
                                          for i, m in enumerate(sel_months)]},
                                {"name": _("Cost saved / year (₹)"),
                                 "data": [None if future[i] else (month_rows[m]["saved"] if m in month_rows else 0)
                                          for i, m in enumerate(sel_months)]}]},
            "cost_dept": {"labels": cost_dept, "ids": [depts[n]["id"] for n in cost_dept],
                          "series": [{"name": _("Cost saved / year (₹)"), "data": [depts[n]["saved"] for n in cost_dept]}]},
            "improvement": {"labels": imp_labels, "counts": imp_counts,
                            "series": [{"name": _("Median improvement %"), "data": imp_values}]},
            "mp_funnel": {"labels": [_("Approved kaizens"), _("MP-worthy"), _("MP forwarded to DM")],
                          "series": [{"name": _("Kaizens"), "data": mp_funnel}]},
            "status": {"labels": [_("Submitted"), _("Approved"), _("Returned")],
                       "series": [{"name": _("Kaizens"),
                                   "data": [status_rows.get(s, 0) for s in ("Submitted", "Approved", "Returned")]}]},
            "ageing": {"labels": [_(b[0]) for b in AGE_BUCKETS],
                       "series": [{"name": _("Waiting for approval"), "data": age_counts}]},
            "turnaround": {"labels": labels, "series": [{"name": _("Average days to approve"), "data": turnaround}]},
        },
        "tables": {
            "scorecard": scorecard,
            "heatmap": {"labels": labels, "months": sel_months,
                        "rows": [{"name": n, "id": depts[n]["id"], "data": depts[n]["months"]} for n in by_master]},
            "latest": latest,
            "dept_tree": dept_tree,
        },
    }


def _avg_days(rows):
    vals = [r["d"] for r in rows if r["d"] is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def dashboard_context(f):
    m = masters()
    fys = fy_choices()
    return dict(f=f, fys=fys if f["fy"] in fys else sorted(set(fys) | {f["fy"]}, reverse=True),
                months=fy_months(f["fy"]), fy_label=fy_label, month_label=month_label,
                cells=m["cells"], pillars=m["pillars"], themes=m["themes"],
                letters=[(l, PQCDSM_LABELS[l]) for l in PQCDSM])


@bp.route("/dashboard")
@login_required
def index():
    f = parse_dashboard_filters(request.args)
    return render_template("dashboard.html", print_mode=False, **dashboard_context(f))


# The numbers depend only on the filters, the language and the data. Many screens (TV mode, managers)
# ask for the same numbers: they are worked out once and shared until the data changes (data_signature)
# or CACHE_SECONDS pass (pending-approval ages count in days, so a minute old is fine).
CACHE_SECONDS = 60
CACHE_SIZE = 64
_cache, _cache_lock = {}, threading.Lock()


def cached_dashboard_data(f):
    key = (current_app.config["DATABASE"], data_signature(), g.get("lang"), tuple(sorted(f.items())))
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    result = build_dashboard_data(f)
    with _cache_lock:
        if len(_cache) >= CACHE_SIZE:
            for old_key, (made, _v) in sorted(_cache.items(), key=lambda kv: kv[1][0])[:CACHE_SIZE // 4]:
                del _cache[old_key]
        _cache[key] = (now, result)
    return result


@bp.route("/dashboard/data")
@login_required
def data():
    return jsonify(cached_dashboard_data(parse_dashboard_filters(request.args)))


@bp.route("/dashboard/version")
@login_required
def version():
    """Polled every few seconds by open dashboards: cheap 'has anything changed?' check."""
    resp = jsonify({"v": data_signature()})
    resp.headers["Cache-Control"] = "no-store"
    return resp
