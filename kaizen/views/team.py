"""
Employees (Supervisor login only) - added 2026-12-23.

A Supervisor gives logins to the employees working under them:
  - add an Employee login (always the Supervisor's own department),
  - or add many at once (2026-12-24): paste a list or upload an Excel file (Emp Code | Name),
  - change the name, reset the password, switch the login off / on again.
An Employee login only fills kaizens and sees its own kaizens (see permissions.py);
those kaizens go HOD -> Admin like every other kaizen.

A Supervisor sees and changes ONLY the Employee logins they gave. Admin sees every Employee
login on the Logins page and can also move one to another Supervisor or delete it.
"""
import io
import re
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)
from openpyxl import Workbook, load_workbook
from werkzeug.security import generate_password_hash

from ..db import execute, get_db, query
from ..helpers import audit, clean_text, now_str, smart_title
from ..i18n import _
from ..kaizen_service import KAIZEN_SELECT
from ..permissions import SUPERVISOR, WORKER, roles_required

bp = Blueprint("team", __name__, url_prefix="/team")

NOT_DELETED = "IFNULL(u.signup_status, '') <> 'Deleted'"
MAX_BULK = 100            # logins per upload (each password takes a moment to protect)
HASH_THREADS = 2
CODE_HEADINGS = ("emp code", "employee code", "emp. code", "emp no", "emp no.", "employee no", "employee no.",
                 "code", "token no", "token no.")
NAME_HEADINGS = ("name", "employee name", "emp name", "full name")


def _my_employee(uid):
    """The Employee login with this id, if this Supervisor gave it - otherwise 404."""
    row = query(f"SELECT u.* FROM users u WHERE u.id = ? AND u.role = ? AND u.supervisor_id = ? AND {NOT_DELETED}",
                (uid, WORKER, g.user["id"]), one=True)
    if row is None:
        abort(404)
    return row


def _temp_password():
    return "Kz@" + secrets.token_hex(3)


@bp.route("/")
@roles_required(SUPERVISOR)
def index():
    me = g.user["id"]
    rows = query(
        "SELECT u.*, "
        "  (SELECT COUNT(*) FROM kaizens k WHERE k.owner_id = u.id AND k.status <> 'Draft') AS n_kaizens, "
        "  (SELECT COUNT(*) FROM kaizens k WHERE k.owner_id = u.id AND +k.status = 'Approved') AS n_approved, "
        "  EXISTS (SELECT 1 FROM password_requests pr WHERE pr.emp_code = u.emp_code "
        "          AND pr.status = 'Pending') AS asked_password "
        f"FROM users u WHERE u.role = ? AND u.supervisor_id = ? AND {NOT_DELETED} "
        "ORDER BY u.active DESC, u.name", (WORKER, me))
    # Latest kaizens submitted by these employees (drafts stay private to the employee)
    recent = query(KAIZEN_SELECT + " WHERE k.status <> 'Draft' AND ou.supervisor_id = ? "
                   "ORDER BY IFNULL(k.submitted_at, k.created_at) DESC, k.id DESC LIMIT 25", (me,))
    return render_template("team/index.html", rows=rows, recent=recent)


def _read_name(errors):
    name = smart_title(request.form.get("name"))[:80] if request.form.get("name") else ""
    if not name:
        errors.append(_("Name is required."))
    return name


@bp.route("/new", methods=["GET", "POST"])
@roles_required(SUPERVISOR)
def new():
    sup = g.user
    if not sup["cell_id"]:
        flash(_("Your login has no department. Please ask Admin to set it."), "danger")
        return redirect(url_for("team.index"))
    if request.method == "POST":
        errors = []
        code = clean_text(request.form.get("emp_code"))[:30]
        if not code:
            errors.append(_("Employee code is required."))
        elif query("SELECT 1 FROM users WHERE emp_code = ?", (code,), one=True):
            errors.append(_("This employee code already exists."))
        name = _read_name(errors)
        password = (request.form.get("password") or "").strip()
        auto = not password
        if auto:
            password = _temp_password()
        elif len(password) < current_app.config["MIN_PASSWORD_LENGTH"]:
            errors.append(_("Initial password must have at least {n} characters.",
                            n=current_app.config["MIN_PASSWORD_LENGTH"]))
        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("team/form.html", u=request.form, new=True)
        d = {"emp_code": code, "name": name, "role": WORKER, "cell_id": sup["cell_id"],
             "supervisor_id": sup["id"], "can_download": 0, "active": 1, "must_change_password": 1}
        try:
            uid = execute("INSERT INTO users (emp_code, name, role, cell_id, supervisor_id, can_download, active, "
                          "must_change_password, password_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (*d.values(), generate_password_hash(password)), commit=False)
        except sqlite3.IntegrityError:           # same code saved by someone else a moment ago
            get_db().rollback()
            flash(_("This employee code already exists."), "danger")
            return render_template("team/form.html", u=request.form, new=True)
        audit("create", "user", uid, {**d, "given_by": "supervisor"}, commit=False)
        get_db().commit()
        if auto:
            flash(_("Login for {name} ({code}) added. Temporary password: {password} – give it to the employee. "
                    "They must change it at first login.", name=name, code=code, password=password), "warning")
        else:
            flash(_("Login for {name} ({code}) added. They must change the password at first login.",
                    name=name, code=code), "success")
        return redirect(url_for("team.index"))
    return render_template("team/form.html", u={}, new=True)


@bp.route("/<int:uid>", methods=["GET", "POST"])
@roles_required(SUPERVISOR)
def edit(uid):
    target = _my_employee(uid)
    if request.method == "POST":
        op = request.form.get("op", "save")
        if op == "reset":
            new_pw = (request.form.get("new_password") or "").strip() or _temp_password()
            if len(new_pw) < current_app.config["MIN_PASSWORD_LENGTH"]:
                flash(_("Password too short."), "danger")
                return redirect(url_for("team.edit", uid=uid))
            # session_version + 1: anybody still logged in with the old password is logged out
            execute("UPDATE users SET password_hash = ?, must_change_password = 1, failed_logins = 0, "
                    "locked_until = NULL, session_version = session_version + 1 WHERE id = ?",
                    (generate_password_hash(new_pw), uid), commit=False)
            execute("UPDATE password_requests SET status = 'Done', handled_by = ?, handled_at = ? "
                    "WHERE emp_code = ? AND status = 'Pending'", (g.user["id"], now_str(), target["emp_code"]),
                    commit=False)
            audit("reset_password", "user", uid, {"emp_code": target["emp_code"], "by": "supervisor"}, commit=False)
            get_db().commit()
            flash(_("New temporary password for {name}: {password} – give it to the employee. "
                    "They must change it at first login.", name=target["name"], password=new_pw), "warning")
            return redirect(url_for("team.edit", uid=uid))

        errors = []
        d = {"name": _read_name(errors), "active": 1 if request.form.get("active") else 0}
        if errors:
            for e in errors:
                flash(e, "danger")
            return redirect(url_for("team.edit", uid=uid))
        changes = {k: [target[k], v] for k, v in d.items() if target[k] != v}
        if changes:
            execute("UPDATE users SET name = ?, active = ? WHERE id = ?", (d["name"], d["active"], uid), commit=False)
            audit("edit", "user", uid, {**changes, "by": "supervisor"}, commit=False)
            get_db().commit()
        flash(_("User saved."), "success")
        return redirect(url_for("team.index"))
    return render_template("team/form.html", u=target, new=False)


# ---------------------------------------------------------------- many logins at once
def _cell_text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)                                  # Excel numbers like 1023.0
    return clean_text(str(v))


def _rows_from_excel(file):
    """(row no., code, name) from the first sheet. Headings 'Emp Code' and 'Name' are looked for in
    the first 5 rows; without them column A = code and column B = name."""
    wb = load_workbook(file, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True, max_row=MAX_BULK + 50))
    wb.close()
    ci, ni, start = 0, 1, 0
    for i, row in enumerate(rows[:5]):
        heads = [_cell_text(v).lower().rstrip(":") for v in row]
        code_i = next((j for j, h in enumerate(heads) if h in CODE_HEADINGS), None)
        name_i = next((j for j, h in enumerate(heads) if h in NAME_HEADINGS), None)
        if code_i is not None and name_i is not None:
            ci, ni, start = code_i, name_i, i + 1
            break
    out = []
    for n, row in enumerate(rows[start:], start=start + 1):
        code = _cell_text(row[ci]) if ci < len(row) else ""
        name = _cell_text(row[ni]) if ni < len(row) else ""
        if code or name:
            out.append((n, code, name))
    return out


def _rows_from_text(text):
    """(line no., code, name) from pasted lines: 'code<TAB>name' (copied from Excel), 'code, name' or
    'code name'. A heading line (Emp Code / Name) is skipped."""
    out = []
    for n, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        if "\t" in line:
            code, _sep, name = line.partition("\t")
        elif re.search(r"[,;]", line):
            code, name = re.split(r"\s*[,;]\s*", line, maxsplit=1)
        else:
            code, _sep, name = line.partition(" ")
        code, name = clean_text(code), clean_text(name.replace("\t", " "))
        if not out and code.lower().rstrip(":") in CODE_HEADINGS:
            continue
        out.append((n, code, name))
    return out


def _add_many(rows, password):
    """Give an Employee login to every good row. Returns (added, problems); bad rows are only reported."""
    sup = g.user
    good, problems, seen = [], [], set()
    for n, code, name in rows:
        name = smart_title(name)[:80] if name else ""
        if not code or not name:
            problems.append(_("Row {n}: employee code and name are both needed.", n=n))
            continue
        if len(code) > 30:
            problems.append(_("Row {n}: employee code {code} is longer than 30 characters.", n=n, code=code[:40]))
            continue
        if code.lower() in seen:
            problems.append(_("Row {n}: {code} is in the list twice - this line was skipped.", n=n, code=code))
            continue
        seen.add(code.lower())
        if query("SELECT 1 FROM users WHERE emp_code = ?", (code,), one=True):
            problems.append(_("Row {n}: {code} already has a login - not changed.", n=n, code=code))
            continue
        good.append((n, code, name, password or _temp_password()))
    # Protecting a password takes a moment (about 0.1 s). Two at a time: twice as fast, and the
    # other processor cores stay free, so nobody else's pages slow down.
    with ThreadPoolExecutor(max_workers=HASH_THREADS) as pool:
        hashes = list(pool.map(generate_password_hash, [pw for _n, _c, _name, pw in good]))
    added = []
    for (n, code, name, pw), pw_hash in zip(good, hashes):
        d = {"emp_code": code, "name": name, "role": WORKER, "cell_id": sup["cell_id"], "supervisor_id": sup["id"],
             "can_download": 0, "active": 1, "must_change_password": 1}
        try:
            uid = execute("INSERT INTO users (emp_code, name, role, cell_id, supervisor_id, can_download, active, "
                          "must_change_password, password_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (*d.values(), pw_hash), commit=False)
        except sqlite3.IntegrityError:           # the same code saved by someone else a moment ago
            problems.append(_("Row {n}: {code} already has a login - not changed.", n=n, code=code))
            continue
        audit("create", "user", uid, {**d, "given_by": "supervisor", "source": "bulk"}, commit=False)
        added.append({"code": code, "name": name, "password": pw})
    return added, problems


@bp.route("/bulk", methods=["GET", "POST"])
@roles_required(SUPERVISOR)
def bulk():
    """Add many Employee logins at once: paste a list or upload an Excel file."""
    if not g.user["cell_id"]:
        flash(_("Your login has no department. Please ask Admin to set it."), "danger")
        return redirect(url_for("team.index"))
    min_len = current_app.config["MIN_PASSWORD_LENGTH"]
    if request.method == "POST":
        password = (request.form.get("password") or "").strip()
        file = request.files.get("file")
        text = request.form.get("names") or ""
        if password and len(password) < min_len:
            flash(_("Initial password must have at least {n} characters.", n=min_len), "danger")
            return render_template("team/bulk.html", names=text, max_rows=MAX_BULK)
        try:
            if file and file.filename:
                if not file.filename.lower().endswith(".xlsx"):
                    flash(_("Please choose an Excel (.xlsx) file."), "danger")
                    return render_template("team/bulk.html", names=text, max_rows=MAX_BULK)
                rows = _rows_from_excel(file)
            else:
                rows = _rows_from_text(text)
        except Exception:  # noqa: BLE001 - not a readable Excel file
            flash(_("This file could not be read. Please save it again in Excel as .xlsx and retry."), "danger")
            return render_template("team/bulk.html", names=text, max_rows=MAX_BULK)
        if not rows:
            flash(_("No employees found. Write one employee per line: employee code, then name."), "warning")
            return render_template("team/bulk.html", names=text, max_rows=MAX_BULK)
        if len(rows) > MAX_BULK:
            flash(_("At most {n} employees at a time. Please split the list.", n=MAX_BULK), "danger")
            return render_template("team/bulk.html", names=text, max_rows=MAX_BULK)
        added, problems = _add_many(rows, password)
        if added:
            audit("bulk_create", "user", None, {"added": len(added), "problems": len(problems),
                                                "given_by": "supervisor"}, commit=False)
        get_db().commit()
        return render_template("team/bulk.html", names="" if added and not problems else text, max_rows=MAX_BULK,
                               added=added, problems=problems, same_password=bool(password), done=True)
    return render_template("team/bulk.html", names="", max_rows=MAX_BULK)


@bp.route("/template.xlsx")
@roles_required(SUPERVISOR)
def template():
    """Blank Excel file to fill: Emp Code | Name."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Employees"
    ws.append(["Emp Code", "Name"])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 16, 34
    for col in ("A",):
        for r in range(2, MAX_BULK + 2):
            ws[f"{col}{r}"].number_format = "@"          # codes stay text (leading zeros kept)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="AFPL_employee_logins.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
