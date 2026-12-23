"""Audit Log (Admin only): searchable history of every change and download."""
import json
import math

from flask import Blueprint, current_app, render_template, request

from ..db import query
from ..helpers import page_number
from ..permissions import roles_required

bp = Blueprint("audit", __name__)


@bp.route("/audit")
@roles_required("admin")
def index():
    q = (request.args.get("q") or "").strip()
    action = request.args.get("action", "")
    d_from = request.args.get("from", "")
    d_to = request.args.get("to", "")
    where, params = ["1=1"], []
    if q:
        where.append("(emp_code LIKE ? OR user_name LIKE ? OR entity LIKE ? OR entity_id LIKE ? OR details LIKE ?)")
        params += [f"%{q}%"] * 5
    if action:
        where.append("action = ?")
        params.append(action)
    if d_from:
        where.append("ts >= ?")
        params.append(d_from)
    if d_to:
        where.append("ts <= ?")
        params.append(d_to + " 23:59:59")
    w = " AND ".join(where)
    page = page_number(request.args.get("page"))
    size = current_app.config["AUDIT_PAGE_SIZE"]
    total = query(f"SELECT COUNT(*) FROM audit_log WHERE {w}", params, one=True)[0]
    rows = query(f"SELECT * FROM audit_log WHERE {w} ORDER BY id DESC LIMIT ? OFFSET ?",
                 params + [size, (page - 1) * size])
    actions = [r["action"] for r in query("SELECT DISTINCT action FROM audit_log ORDER BY action")]

    def pretty(details):
        if not details:
            return ""
        try:
            return json.dumps(json.loads(details), ensure_ascii=False, indent=1)
        except ValueError:
            return details

    args = {k: v for k, v in {"q": q, "action": action, "from": d_from, "to": d_to}.items() if v}
    return render_template("audit.html", rows=rows, actions=actions, q=q, action=action, d_from=d_from,
                           d_to=d_to, page=page, pages=max(math.ceil(total / size), 1), total=total,
                           pretty=pretty, args=args)
