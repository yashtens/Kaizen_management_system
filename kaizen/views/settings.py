"""
Settings (Kaizen coordinator / Admin):
master lists, monthly targets, default financial year, users, bulk user
import, and 'forgot password' requests.

Rules:
- Coordinator: master lists, targets, FY, add/edit Employees and HODs.
- Admin: everything, including Coordinator/Admin users and Download permission.
"""
import secrets
import sqlite3

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from openpyxl import load_workbook
from werkzeug.security import generate_password_hash

from ..db import execute, get_db, get_setting, query, set_setting
from ..helpers import (audit, clean_text, current_fy, fy_label, fy_months, is_valid_fy,
                       month_label, now_str, smart_title, to_id)
from ..kaizen_service import fy_choices
from .. import helpers, i18n
from ..i18n import _
from ..permissions import DEPT_ROLES, LOGIN_TYPES, MANAGER_ROLES, ROLE_LABELS, SUPERVISOR, WORKER, roles_required

bp = Blueprint("settings", __name__, url_prefix="/settings")

MASTER_KINDS = {"cells": "Cells / Departments", "pillars": "Pillars", "themes": "Kaizen Themes",
                "machines": "Parts / Machines"}
# Column on "kaizens" that points at each master list
MASTER_COL = {"cells": "cell_id", "pillars": "pillar_id", "themes": "theme_id", "machines": "machine_id"}
PROTECTED = {("themes", "other")}     # "Other" theme opens the text box, so it cannot be renamed


def _is_admin():
    return g.user["role"] == "admin"


@bp.route("/")
@roles_required(*MANAGER_ROLES)
def index():
    pending_pw = query("SELECT COUNT(*) FROM password_requests WHERE status = 'Pending'", one=True)[0]
    pending_su = query("SELECT COUNT(*) FROM users WHERE signup_status = 'Pending'", one=True)[0]
    return render_template("settings/index.html", kinds=MASTER_KINDS, pending_pw=pending_pw,
                           pending_su=pending_su)


# ---------------------------------------------------------------- self sign-ups
@bp.route("/signups", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def signups():
    """Approve or reject logins that employees created themselves."""
    if request.method == "POST":
        op = request.form.get("op")
        uid = to_id(request.form.get("id"))
        target = query("SELECT * FROM users WHERE id = ? AND signup_status = 'Pending'", (uid,), one=True)
        if target is None:
            flash(_("This sign-up was already handled."), "info")
        elif op == "approve":
            # sign-up is closed; an old request becomes a HOD login (the only login type besides Admin)
            cell = to_id(request.form.get("cell_id"))
            if not cell or not query("SELECT 1 FROM cells WHERE id = ?", (cell,), one=True):
                cell = target["cell_id"]
            execute("UPDATE users SET active = 1, signup_status = NULL, role = 'hod', cell_id = ?, "
                    "failed_logins = 0, locked_until = NULL WHERE id = ?", (cell, uid))
            audit("approve_signup", "user", uid, {"emp_code": target["emp_code"], "name": target["name"],
                                                  "cell_id": [target["cell_id"], cell]})
            flash(_("Login approved for {name} ({code}). They can log in now.",
                    name=target["name"], code=target["emp_code"]), "success")
        elif op == "reject":
            try:
                execute("DELETE FROM users WHERE id = ?", (uid,))
            except sqlite3.IntegrityError:   # already linked to a kaizen: keep it, but never active
                get_db().rollback()
                execute("UPDATE users SET signup_status = NULL, active = 0 WHERE id = ?", (uid,))
            audit("reject_signup", "user", uid, {"emp_code": target["emp_code"], "name": target["name"]})
            flash(_("Sign-up of {name} ({code}) rejected and removed.",
                    name=target["name"], code=target["emp_code"]), "success")
        return redirect(url_for("settings.signups"))

    rows = query("SELECT u.*, c.name AS cell_name FROM users u LEFT JOIN cells c ON c.id = u.cell_id "
                 "WHERE u.signup_status = 'Pending' ORDER BY u.created_at")
    # HODs who signed up themselves get access at once: listed here so Admin can check them
    hod_rows = query("SELECT u.id, u.emp_code, u.name, u.active, u.role, u.created_at, c.name AS cell_name "
                     "FROM users u LEFT JOIN cells c ON c.id = u.cell_id "
                     "WHERE u.id IN (SELECT CAST(entity_id AS INTEGER) FROM audit_log "
                     "WHERE action = 'signup_hod' AND entity = 'user') AND IFNULL(u.signup_status, '') <> 'Deleted' "
                     "ORDER BY u.created_at DESC LIMIT 100")
    return render_template("settings/signups.html", rows=rows, cells=_cells(), hod_rows=hod_rows)


# ---------------------------------------------------------------- language
@bp.route("/language", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def language():
    """
    Default language of the portal: used on the login page and for anyone who
    has not yet chosen a language. Each employee can still pick their own
    language on the login page or from the menu.
    """
    if request.method == "POST" and request.form.get("form") == "voice":
        new = "1" if request.form.get("voice_typing") else "0"
        old = "1" if helpers.voice_typing_on() else "0"
        set_setting(helpers.VOICE_TYPING_KEY, new)
        audit("edit", "app_settings", helpers.VOICE_TYPING_KEY, {"voice_typing": [old, new]})
        flash(_("Voice typing switched on.") if new == "1" else _("Voice typing switched off."), "success")
        return redirect(url_for("settings.language"))
    if request.method == "POST":
        new = (request.form.get("default_language") or "").strip().lower()
        if not i18n.is_supported(new):
            flash(_("Please choose a language."), "danger")
            return redirect(url_for("settings.language"))
        old = get_setting("default_language", i18n.DEFAULT_LANG)
        set_setting("default_language", new)
        audit("edit", "app_settings", "default_language", {"default_language": [old, new]})
        if request.form.get("apply_all"):
            execute("UPDATE users SET lang = ?", (new,))
            audit("edit", "users", None, {"lang_for_all_users": new})
            session["lang"] = new        # your own screen changes straight away too
            g.lang = new
            flash(_("Default language saved and applied to every user."), "success")
        else:
            flash(_("Default language saved."), "success")
        return redirect(url_for("settings.language"))

    counts = {r["lang"] or "": r["n"] for r in query(
        "SELECT lang, COUNT(*) AS n FROM users WHERE active = 1 GROUP BY lang")}
    return render_template("settings/language.html",
                           default_language=get_setting("default_language", i18n.DEFAULT_LANG),
                           counts=counts, not_set=counts.get("", 0),
                           voice_on=helpers.voice_typing_on())


# ---------------------------------------------------------------- master lists
@bp.route("/masters/<kind>", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def masters(kind):
    if kind not in MASTER_KINDS:
        abort(404)
    if request.method == "POST":
        op = request.form.get("op")
        name = clean_text(request.form.get("name"))[:80]
        if kind == "cells":
            name = smart_title(name)
        elif kind == "pillars":
            name = name.upper()
        # Parts / machines also carry a short code and the department they belong to
        extra, extra_sql = {}, ""
        if kind == "machines":
            extra["code"] = clean_text(request.form.get("code"))[:40] or None
            dept = to_id(request.form.get("cell_id"))
            extra["cell_id"] = dept if dept and query(
                "SELECT 1 FROM cells WHERE id = ?", (dept,), one=True) else None
            extra_sql = ", code = ?, cell_id = ?"
        item_id = request.form.get("id", type=int)
        item = query(f"SELECT * FROM {kind} WHERE id = ?", (item_id,), one=True) if item_id else None

        if op == "bulk" and kind == "machines":
            # Paste a whole list, one name per line – quickest way to set the plant up
            added, skipped = 0, 0
            order = query(f"SELECT IFNULL(MAX(sort_order), 0) + 1 FROM {kind}", one=True)[0]
            for raw in (request.form.get("names") or "").splitlines()[:500]:
                one = clean_text(raw)[:80]
                if not one:
                    continue
                if query(f"SELECT 1 FROM {kind} WHERE name = ?", (one,), one=True):
                    skipped += 1
                    continue
                new_id = execute(f"INSERT INTO {kind}(name, cell_id, sort_order) VALUES (?, ?, ?)",
                                 (one, extra["cell_id"], order))
                audit("create", kind, new_id, {"name": one})
                added, order = added + 1, order + 1
            if added:
                flash(_("{n} name(s) added.", n=added), "success")
            if skipped:
                flash(_("{n} name(s) were already in the list.", n=skipped), "info")
            if not added and not skipped:
                flash(_("Please type a name."), "danger")
        elif op == "add":
            if not name:
                flash(_("Please type a name."), "danger")
            elif query(f"SELECT 1 FROM {kind} WHERE name = ?", (name,), one=True):
                flash(_("'{name}' already exists.", name=name), "warning")
            else:
                order = query(f"SELECT IFNULL(MAX(sort_order), 0) + 1 FROM {kind}", one=True)[0]
                cols = "name, sort_order" + (", code, cell_id" if kind == "machines" else "")
                marks = "?, ?" + (", ?, ?" if kind == "machines" else "")
                vals = (name, order) + ((extra["code"], extra["cell_id"]) if kind == "machines" else ())
                new_id = execute(f"INSERT INTO {kind}({cols}) VALUES ({marks})", vals)
                audit("create", kind, new_id, dict({"name": name}, **extra))
                flash(_("'{name}' added.", name=name), "success")
        elif item is None:
            abort(404)
        elif (kind, item["name"].lower()) in PROTECTED and op in ("rename", "toggle"):
            flash(_("'{name}' is a system entry and cannot be renamed or deactivated.", name=item["name"]), "warning")
        elif op == "rename":
            order = request.form.get("sort_order", type=int)
            if not name:
                flash(_("Name cannot be empty."), "danger")
            elif query(f"SELECT 1 FROM {kind} WHERE name = ? AND id <> ?", (name, item_id), one=True):
                flash(_("'{name}' already exists. Use a different name.", name=name), "warning")
            else:
                execute(f"UPDATE {kind} SET name = ?, sort_order = ?{extra_sql} WHERE id = ?",
                        (name, order if order is not None else item["sort_order"])
                        + tuple(extra.values()) + (item_id,))
                audit("edit", kind, item_id, dict({"name": [item["name"], name],
                                                   "sort_order": [item["sort_order"], order]}, **extra))
                flash(_("Saved. All kaizens now show the new name."), "success")
        elif op == "toggle":
            execute(f"UPDATE {kind} SET active = ? WHERE id = ?", (0 if item["active"] else 1, item_id))
            audit("edit", kind, item_id, {"active": [item["active"], 0 if item["active"] else 1]})
            flash(_("'{name}' deactivated.", name=item["name"]) if item["active"]
                  else _("'{name}' activated.", name=item["name"]), "success")
        elif op == "delete":
            col = MASTER_COL[kind]
            used = query(f"SELECT COUNT(*) FROM kaizens WHERE {col} = ?", (item_id,), one=True)[0]
            if kind == "cells":
                used += query("SELECT COUNT(*) FROM users WHERE cell_id = ? AND IFNULL(signup_status, '') <> 'Deleted'", (item_id,), one=True)[0]
            if used or (kind, item["name"].lower()) in PROTECTED:
                flash(_("'{name}' is in use, so it cannot be deleted. Deactivate it instead.", name=item["name"]), "warning")
            else:
                execute(f"DELETE FROM {kind} WHERE id = ?", (item_id,))
                audit("delete", kind, item_id, {"name": item["name"]})
                flash(_("'{name}' deleted.", name=item["name"]), "success")
        return redirect(url_for("settings.masters", kind=kind))

    col = MASTER_COL[kind]
    join = ", (SELECT c.name FROM cells c WHERE c.id = m.cell_id) AS cell" if kind == "machines" else ""
    items = query(f"SELECT m.*, (SELECT COUNT(*) FROM kaizens k WHERE k.{col} = m.id) AS used{join} "
                  f"FROM {kind} m ORDER BY m.sort_order, m.name")
    cells = query("SELECT id, name FROM cells WHERE active = 1 ORDER BY sort_order, name") \
        if kind == "machines" else []
    return render_template("settings/masters.html", kind=kind, title=MASTER_KINDS[kind], items=items,
                           kinds=MASTER_KINDS, cells=cells)


# ---------------------------------------------------------------- targets & FY
@bp.route("/targets", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def targets():
    fy = request.values.get("fy", "")
    fy = fy if is_valid_fy(fy) else (get_setting("default_fy") or current_fy())
    months = fy_months(fy)
    if request.method == "POST":
        changes, errors = {}, []
        old = {r["month_key"]: r["target"] for r in query("SELECT * FROM monthly_targets")}
        for m in months:
            raw = (request.form.get(f"t_{m}") or "").strip()
            if raw == "":
                val = 0
            elif to_id(raw) is not None and to_id(raw) <= 100000:
                val = to_id(raw)
            else:
                errors.append(month_label(m))
                continue
            if old.get(m, 0) != val:
                changes[m] = [old.get(m, 0), val]
            execute("INSERT INTO monthly_targets(month_key, target) VALUES (?, ?) "
                    "ON CONFLICT(month_key) DO UPDATE SET target = excluded.target", (m, val), commit=False)
        get_db().commit()
        if changes:
            audit("edit", "monthly_targets", fy, changes)
        if errors:
            flash(_("Targets must be whole numbers. Not saved for: {months}", months=", ".join(errors)), "danger")
        else:
            flash(_("Monthly targets saved."), "success")
        return redirect(url_for("settings.targets", fy=fy))
    tmap = {r["month_key"]: r["target"] for r in query(
        "SELECT * FROM monthly_targets WHERE month_key BETWEEN ? AND ?", (months[0], months[-1]))}
    fys = sorted(set(fy_choices()) | {fy, _next_fy(current_fy())}, reverse=True)
    return render_template("settings/targets.html", fy=fy, months=months, tmap=tmap, fys=fys,
                           fy_label=fy_label, month_label=month_label)


def _next_fy(fy):
    s = int(fy[:2]) + 1
    return f"{s % 100:02d}{(s + 1) % 100:02d}"


@bp.route("/fy", methods=["POST"])
@roles_required(*MANAGER_ROLES)
def set_fy():
    fy = request.form.get("default_fy", "")
    if is_valid_fy(fy):
        old = get_setting("default_fy")
        set_setting("default_fy", fy)
        audit("edit", "app_settings", "default_fy", {"default_fy": [old, fy]})
        flash(_("Default financial year set to {fy}.", fy=fy_label(fy)), "success")
    return redirect(url_for("settings.targets", fy=fy))


# ---------------------------------------------------------------- users
def _role_choices(current=None):
    """
    Logins are Supervisor, HOD or Admin (LOGIN_TYPES); only Admin may give the Admin role.
    Supervisor is stored as 'employee'. The old role 'coordinator' is kept only for the account
    that already has it, so its other details can still be saved.
    """
    if current == WORKER:
        return [WORKER]           # an Employee login stays an Employee login (given by a Supervisor)
    roles = list(LOGIN_TYPES) if _is_admin() else [SUPERVISOR, "hod"]
    if current and current not in roles and _is_admin():
        roles.append(current)
    return [r for r in ROLE_LABELS if r in roles]


def _supervisors():
    """Active Supervisor logins with a department - an Employee login can be moved to one of them."""
    return query("SELECT u.id, u.name, u.emp_code, u.cell_id, c.name AS cell_name FROM users u "
                 "LEFT JOIN cells c ON c.id = u.cell_id WHERE u.role = ? AND u.active = 1 "
                 "AND u.cell_id IS NOT NULL AND IFNULL(u.signup_status, '') <> 'Deleted' ORDER BY u.name",
                 (SUPERVISOR,))


def _employee_count(supervisor_id):
    """Employee logins (not deleted) that a Supervisor gave."""
    return query("SELECT COUNT(*) FROM users WHERE role = ? AND supervisor_id = ? "
                 "AND IFNULL(signup_status, '') <> 'Deleted'", (WORKER, supervisor_id), one=True)[0]


def _check_can_manage(target):
    """Coordinators may not change Admin or Coordinator accounts."""
    if not _is_admin() and target["role"] in MANAGER_ROLES:
        abort(403)


@bp.route("/users")
@roles_required(*MANAGER_ROLES)
def users():
    q = (request.args.get("q") or "").strip()
    role = request.args.get("role", "")
    where, params = ["1=1"], []
    if q:
        where.append("(u.emp_code LIKE ? OR u.name LIKE ?)")
        params += [f"%{q}%"] * 2
    if role in ROLE_LABELS:
        where.append("u.role = ?")
        params.append(role)
    where.append("IFNULL(u.signup_status, '') <> 'Deleted'")      # deleted logins are not listed
    rows = query("SELECT u.*, c.name AS cell_name, s.name AS supervisor_name, s.active AS supervisor_active "
                 "FROM users u LEFT JOIN cells c ON c.id = u.cell_id LEFT JOIN users s ON s.id = u.supervisor_id "
                 f"WHERE {' AND '.join(where)} ORDER BY u.active DESC, u.name", params)
    return render_template("settings/users.html", rows=rows, q=q, role=role)


def _read_user_form(existing=None):
    errors, d = [], {}
    if existing is None:
        d["emp_code"] = clean_text(request.form.get("emp_code"))[:30]
        if not d["emp_code"]:
            errors.append(_("Employee code is required."))
        elif query("SELECT 1 FROM users WHERE emp_code = ?", (d["emp_code"],), one=True):
            errors.append(_("This employee code already exists."))
    d["name"] = smart_title(request.form.get("name"))[:80] if request.form.get("name") else ""
    if not d["name"]:
        errors.append(_("Name is required."))
    d["role"] = request.form.get("role", "hod")
    if d["role"] not in _role_choices(existing["role"] if existing is not None else None):
        errors.append(_("You cannot give this role."))
    if d["role"] == WORKER and (existing is None or existing["role"] != WORKER):
        return d, errors          # refused above: only a Supervisor gives an Employee login
    if d["role"] == WORKER:
        # Employee login: works under one Supervisor and always in that Supervisor's department
        sup = to_id(request.form.get("supervisor_id"))
        sup_row = next((s for s in _supervisors() if s["id"] == sup), None)
        if sup_row is None:
            errors.append(_("Choose the Supervisor this employee works under."))
            d["supervisor_id"], d["cell_id"] = existing["supervisor_id"], existing["cell_id"]
        else:
            d["supervisor_id"], d["cell_id"] = sup_row["id"], sup_row["cell_id"]
        d["can_download"] = 0
        d["active"] = 1 if request.form.get("active") else 0
        return d, errors
    cell = to_id(request.form.get("cell_id"))
    d["cell_id"] = cell if cell and query("SELECT 1 FROM cells WHERE id = ?", (cell,), one=True) else None
    if d["role"] == "hod" and not d["cell_id"]:
        errors.append(_("A HOD must have a department."))
    if d["role"] == SUPERVISOR and not d["cell_id"]:
        errors.append(_("A Supervisor must have a department."))
    if _is_admin():
        d["can_download"] = 1 if request.form.get("can_download") else 0
    elif existing is None:
        d["can_download"] = 1 if d["role"] in DEPT_ROLES else 0    # default rule; Admin can change it
    if existing is not None:
        d["active"] = 1 if request.form.get("active") else 0
    return d, errors


@bp.route("/users/new", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def user_new():
    if request.method == "POST":
        d, errors = _read_user_form()
        password = request.form.get("password") or ""
        if len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            errors.append(_("Initial password must have at least {n} characters.",
                            n=current_app.config["MIN_PASSWORD_LENGTH"]))
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("settings/user_form.html", u=request.form, new=True,
                                   roles=_role_choices(), cells=_cells())
        d["password_hash"] = generate_password_hash(password)
        d["must_change_password"] = 1
        cols = ", ".join(d)
        uid = execute(f"INSERT INTO users ({cols}) VALUES ({', '.join('?' for _ in d)})", tuple(d.values()))
        audit("create", "user", uid, {k: v for k, v in d.items() if k != "password_hash"})
        flash(_("User {name} ({code}) added. They must change the password at first login.",
                    name=d["name"], code=d["emp_code"]), "success")
        return redirect(url_for("settings.users"))
    return render_template("settings/user_form.html", u={"role": "hod", "active": 1}, new=True,
                           roles=_role_choices(), cells=_cells())


@bp.route("/users/<int:uid>", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def user_edit(uid):
    target = query("SELECT * FROM users WHERE id = ?", (uid,), one=True)
    if target is None:
        abort(404)
    _check_can_manage(target)
    if request.method == "POST":
        op = request.form.get("op", "save")
        if op == "reset":
            new_pw = (request.form.get("new_password") or "").strip() or ("Kz@" + secrets.token_hex(3))
            if len(new_pw) < current_app.config["MIN_PASSWORD_LENGTH"]:
                flash(_("Password too short."), "danger")
                return redirect(url_for("settings.user_edit", uid=uid))
            # session_version + 1: anybody still logged in with the old password is logged out
            execute("UPDATE users SET password_hash = ?, must_change_password = 1, failed_logins = 0, "
                    "locked_until = NULL, session_version = session_version + 1 WHERE id = ?",
                    (generate_password_hash(new_pw), uid))
            execute("UPDATE password_requests SET status = 'Done', handled_by = ?, handled_at = ? "
                    "WHERE emp_code = ? AND status = 'Pending'", (g.user["id"], now_str(), target["emp_code"]))
            audit("reset_password", "user", uid, {"emp_code": target["emp_code"]})
            flash(_("New temporary password for {name}: {password} – give it to the employee. "
                    "They must change it at first login.", name=target["name"], password=new_pw), "warning")
            return redirect(url_for("settings.user_edit", uid=uid))

        d, errors = _read_user_form(existing=target)
        if uid == g.user["id"] and (d.get("active") == 0 or d["role"] != target["role"]):
            errors.append(_("You cannot deactivate yourself or change your own role."))
        team = _employee_count(uid) if target["role"] == SUPERVISOR else 0
        if team and d["role"] != SUPERVISOR:
            errors.append(_("{name} still has {n} employee login(s). Move them to another Supervisor first "
                            "(open each employee login and choose the new Supervisor).", name=target["name"], n=team))
        if errors:
            for e in errors:
                flash(e, "danger")
            return redirect(url_for("settings.user_edit", uid=uid))
        if d.get("active") == 1 and target["signup_status"] == "Pending":
            d["signup_status"] = None          # activating a self sign-up = approving it
        changes = {k: [target[k], v] for k, v in d.items() if target[k] != v}
        if changes:
            execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in d)} WHERE id = ?", (*d.values(), uid),
                    commit=False)
            audit("edit", "user", uid, changes, commit=False)
            if team and "cell_id" in changes:
                # the Supervisor's employees move to the new department with them
                execute("UPDATE users SET cell_id = ? WHERE role = ? AND supervisor_id = ?",
                        (d["cell_id"], WORKER, uid), commit=False)
                audit("edit", "user", uid, {"employees_moved_to_cell": d["cell_id"], "employees": team},
                      commit=False)
            get_db().commit()
        flash(_("User saved."), "success")
        return redirect(url_for("settings.users"))
    supervisor = None
    if target["supervisor_id"]:
        supervisor = query("SELECT id, name, active FROM users WHERE id = ?", (target["supervisor_id"],), one=True)
    return render_template("settings/user_form.html", u=target, new=False, roles=_role_choices(target["role"]),
                           cells=_cells(include_inactive=True), supervisors=_supervisors(),
                           supervisor=supervisor,
                           team_count=_employee_count(uid) if target["role"] == SUPERVISOR else 0)


def _user_links(uid):
    """How many records name this user (kaizens, approvals, correction requests)."""
    return query(
        "SELECT (SELECT COUNT(*) FROM kaizens WHERE owner_id = :u OR created_by = :u OR approved_by = :u "
        "        OR hod_approved_by = :u OR updated_by = :u) "
        "     + (SELECT COUNT(*) FROM correction_requests WHERE requested_by = :u OR handled_by = :u) "
        "     + (SELECT COUNT(*) FROM password_requests WHERE handled_by = :u)", {"u": uid}, one=True)[0]


@bp.route("/users/<int:uid>/delete", methods=["POST"])
@roles_required(*MANAGER_ROLES)
def user_delete(uid):
    """
    Delete a user's access.
    - Never used (no kaizens, approvals or requests): the user is removed completely.
    - Used: the login is removed for good (cannot log in, not listed, employee code free again),
      but the name stays on their kaizens and approvals, so the history is not lost.
    Coordinators cannot delete Admin / Coordinator accounts; nobody can delete themselves.
    """
    target = query("SELECT * FROM users WHERE id = ? AND IFNULL(signup_status, '') <> 'Deleted'", (uid,), one=True)
    if target is None:
        abort(404)
    _check_can_manage(target)
    if uid == g.user["id"]:
        flash(_("You cannot delete your own login."), "danger")
        return redirect(url_for("settings.user_edit", uid=uid))
    team = _employee_count(uid) if target["role"] == SUPERVISOR else 0
    if team:
        flash(_("{name} still has {n} employee login(s). Move them to another Supervisor first "
                "(open each employee login and choose the new Supervisor).", name=target["name"], n=team), "danger")
        return redirect(url_for("settings.user_edit", uid=uid))
    if target["role"] == "admin" and query("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 "
                                           "AND id <> ?", (uid,), one=True)[0] == 0:
        flash(_("This is the only active Admin. Make someone else Admin first."), "danger")
        return redirect(url_for("settings.user_edit", uid=uid))

    info = {"emp_code": target["emp_code"], "name": target["name"], "role": target["role"],
            "cell_id": target["cell_id"]}
    links = _user_links(uid)
    removed = False
    if not links:
        try:
            execute("DELETE FROM users WHERE id = ?", (uid,))
            removed = True
        except sqlite3.IntegrityError:          # linked somewhere we did not count: keep the name instead
            get_db().rollback()
    if not removed:
        execute("UPDATE users SET active = 0, signup_status = 'Deleted', role = 'employee', cell_id = NULL, "
                "can_download = 0, password_hash = ?, failed_logins = 0, locked_until = NULL, "
                "emp_code = emp_code || '~deleted-' || id WHERE id = ?",
                (generate_password_hash(secrets.token_urlsafe(24)), uid))
    audit("delete", "user", uid, {**info, "records_kept": links, "removed_completely": removed})
    if removed:
        flash(_("User {name} ({code}) deleted.", name=target["name"], code=target["emp_code"]), "success")
    else:
        flash(_("Access of {name} ({code}) deleted. They can no longer log in. Their name stays on {n} "
                "earlier record(s) for history.", name=target["name"], code=target["emp_code"], n=links), "success")
    return redirect(url_for("settings.users"))


def _cells(include_inactive=False):
    """Departments for dropdowns. The user form also needs inactive ones, so a user's
    current (now inactive) department is not lost when the form is saved."""
    where = "" if include_inactive else "WHERE active = 1"
    return query(f"SELECT id, name, active FROM cells {where} ORDER BY sort_order, name")


@bp.route("/users/import", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def users_import():
    """
    Bulk import from Excel. First sheet, header in row 1:
        Emp Code | Name | Department | Role | Download
    Role: Supervisor / HOD / Admin (blank = HOD; a Supervisor or HOD needs a department).
    Existing employee codes are updated (password is not changed).
    """
    result = None
    if request.method == "POST":
        file = request.files.get("file")
        init_pw = request.form.get("initial_password") or ""
        if not file or not file.filename.lower().endswith(".xlsx"):
            flash(_("Please choose an Excel (.xlsx) file."), "danger")
        elif len(init_pw) < current_app.config["MIN_PASSWORD_LENGTH"]:
            flash(_("Please give an initial password for new users (min. {n} characters).",
                  n=current_app.config["MIN_PASSWORD_LENGTH"]), "danger")
        else:
            try:
                result = _import_users(file, init_pw)
            except Exception:  # noqa: BLE001 - corrupt or non-Excel file
                get_db().rollback()
                flash(_("This file could not be read. Please save it again in Excel as .xlsx and retry."), "danger")
                return render_template("settings/users_import.html", result=None)
            audit("bulk_import", "user", None, {"added": result["added"], "updated": result["updated"],
                                                "errors": len(result["errors"])})
    return render_template("settings/users_import.html", result=result)


@bp.route("/users/template.xlsx")
@roles_required(*MANAGER_ROLES)
def users_template():
    """Empty Excel template for the bulk user import, with the department list on a 2nd sheet."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.worksheet.datavalidation import DataValidation
    from flask import send_file

    wb = Workbook()
    ws = wb.active
    ws.title = "Users"
    ws.append(["Emp Code", "Name", "Department", "Role", "Download"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDE", (12, 28, 22, 16, 10)):
        ws.column_dimensions[col].width = w
    lists = wb.create_sheet("Lists")
    lists.append(["Departments", "Roles", "Download"])
    cells = [r["name"] for r in _cells()]
    roles = ["HOD", "Admin"] if _is_admin() else ["HOD"]
    for i in range(max(len(cells), len(roles), 2)):
        lists.append([cells[i] if i < len(cells) else None, roles[i] if i < len(roles) else None,
                      ["Yes", "No"][i] if i < 2 else None])
    # Dropdowns in the Users sheet (rows 2-2000) so spellings stay correct
    for col, ref in (("C", f"Lists!$A$2:$A${len(cells) + 1}"), ("D", f"Lists!$B$2:$B${len(roles) + 1}"),
                     ("E", "Lists!$C$2:$C$3")):
        dv = DataValidation(type="list", formula1=ref, allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}2000")
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="AFPL_user_import_template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _import_users(file, init_pw):
    role_map = {"hod": "hod", "supervisor": SUPERVISOR, "employee": SUPERVISOR, "sup": SUPERVISOR,
                "hod (department super admin)": "hod", "department super admin": "hod", "dept coordinator": "hod", "department coordinator": "hod",
                "admin": "admin"}
    cells = {r["name"].lower(): r["id"] for r in query("SELECT id, name FROM cells")}
    wb = load_workbook(file, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return {"added": 0, "updated": 0, "errors": ["The file is empty."]}
    header = [str(h or "").strip().lower() for h in rows[0]]

    def col(*names):
        for n in names:
            if n in header:
                return header.index(n)
        return None

    ci = {"code": col("emp code", "employee code", "emp. code", "code"), "name": col("name", "employee name"),
          "dept": col("department", "cell", "cell / department", "dept"), "role": col("role"),
          "dl": col("download", "can download")}
    if ci["code"] is None or ci["name"] is None:
        return {"added": 0, "updated": 0, "errors": ["Row 1 must have 'Emp Code' and 'Name' columns."]}

    added = updated = 0
    errors = []
    pw_hash = generate_password_hash(init_pw)
    for n, row in enumerate(rows[1:], start=2):
        def val(key):
            i = ci[key]
            return clean_text(row[i]) if i is not None and i < len(row) and row[i] is not None else ""
        code, name = val("code"), smart_title(val("name"))
        if code.endswith(".0"):
            code = code[:-2]                       # Excel numbers like 1234.0
        if not code and not name:
            continue
        if not code or not name:
            errors.append(_("Row {n}: Emp Code and Name are both required.", n=n))
            continue
        role_txt = val("role").lower()
        role = role_map.get(role_txt or "hod")          # blank role = HOD
        if role is None:
            errors.append(_("Row {n}: unknown role '{role}'.", n=n, role=val("role")))
            continue
        if role in MANAGER_ROLES and not _is_admin():
            errors.append(_("Row {n}: only Admin can create role '{role}'.", n=n, role=_(ROLE_LABELS[role])))
            continue
        dept = val("dept")
        cell_id = cells.get(smart_title(dept).lower()) if dept else None
        if role == "hod" and cell_id is None:
            errors.append(_("Row {n}: a HOD needs a department from the Cells list – row skipped.", n=n))
            continue
        if role == SUPERVISOR and cell_id is None:
            errors.append(_("Row {n}: a Supervisor needs a department from the Cells list – row skipped.", n=n))
            continue
        if dept and cell_id is None:
            errors.append(_("Row {n}: department '{dept}' not found in Cells list "
                            "(user saved without department).", n=n, dept=dept))
        dl_raw = val("dl").lower()
        can_dl = 1 if dl_raw in ("yes", "y", "1", "true") else 0 if dl_raw else 1
        if not _is_admin():
            can_dl = 1 if role in DEPT_ROLES else 0
        existing = query("SELECT * FROM users WHERE emp_code = ?", (code,), one=True)
        if existing:
            if existing["role"] == WORKER:
                errors.append(_("Row {n}: {code} is an Employee login given by a Supervisor – not changed.",
                                n=n, code=code))
                continue
            if existing["role"] in MANAGER_ROLES and not _is_admin():
                errors.append(_("Row {n}: {code} is a Coordinator/Admin account – not changed.", n=n, code=code))
                continue
            # the same rules as on the Logins page
            if role != existing["role"]:
                if existing["id"] == g.user["id"]:
                    errors.append(_("Row {n}: you cannot change your own role – row skipped.", n=n))
                    continue
                if existing["role"] == "admin" and existing["active"] and query(
                        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1 AND id <> ?",
                        (existing["id"],), one=True)[0] == 0:
                    errors.append(_("Row {n}: {code} is the only Admin – role not changed.", n=n, code=code))
                    continue
            team = _employee_count(existing["id"]) if existing["role"] == SUPERVISOR else 0
            if team and role != SUPERVISOR:
                errors.append(_("Row {n}: {code} still has {count} employee login(s) – role not changed. Move "
                                "them to another Supervisor first.", n=n, code=code, count=team))
                continue
            new_vals = {"name": name, "cell_id": cell_id, "role": role}
            if _is_admin():
                new_vals["can_download"] = can_dl          # only Admin may change download rights
            changes = {k: [existing[k], v] for k, v in new_vals.items() if existing[k] != v}
            if changes:
                execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in new_vals)} WHERE id = ?",
                        (*new_vals.values(), existing["id"]), commit=False)
                audit("edit", "user", existing["id"], {"source": "bulk import", **changes}, commit=False)
                if team and "cell_id" in changes:
                    # the Supervisor's employees move to the new department with them
                    execute("UPDATE users SET cell_id = ? WHERE role = ? AND supervisor_id = ?",
                            (cell_id, WORKER, existing["id"]), commit=False)
                    audit("edit", "user", existing["id"], {"employees_moved_to_cell": cell_id, "employees": team},
                          commit=False)
                updated += 1
        else:
            uid = execute("INSERT INTO users(emp_code, name, cell_id, role, can_download, password_hash, "
                          "must_change_password) VALUES (?, ?, ?, ?, ?, ?, 1)",
                          (code, name, cell_id, role, can_dl, pw_hash), commit=False)
            audit("create", "user", uid, {"source": "bulk import", "emp_code": code, "name": name,
                                          "cell_id": cell_id, "role": role, "can_download": can_dl}, commit=False)
            added += 1
    get_db().commit()
    return {"added": added, "updated": updated, "errors": errors}


# ---------------------------------------------------------------- password requests
@bp.route("/password-requests", methods=["GET", "POST"])
@roles_required(*MANAGER_ROLES)
def password_requests():
    if request.method == "POST":
        rid = to_id(request.form.get("id"))
        execute("UPDATE password_requests SET status = 'Closed', handled_by = ?, handled_at = ? WHERE id = ?",
                (g.user["id"], now_str(), rid))
        audit("close_request", "password_request", rid)
        flash(_("Request closed."), "success")
        return redirect(url_for("settings.password_requests"))
    rows = query("SELECT pr.*, u.id AS user_id, u.name, u.role FROM password_requests pr "
                 "LEFT JOIN users u ON u.emp_code = pr.emp_code "
                 "ORDER BY pr.status = 'Pending' DESC, pr.id DESC LIMIT 200")
    return render_template("settings/password_requests.html", rows=rows)
