"""
auth.py - Login, logout, forgot password, change password and the
30-minute idle auto-logout.
"""
import time
from datetime import datetime, timedelta

from flask import (Blueprint, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import i18n
from .db import execute, get_db, get_setting, query
from .helpers import audit, is_local_url, now_str
from .i18n import _
from .permissions import can_log_in, login_required

bp = Blueprint("auth", __name__)

# Pages a user may open even while forced to change their password
_ALLOWED_DURING_PW_CHANGE = {"auth.change_password", "auth.logout", "static"}


# ------------------------------------------------------------------ language
def pick_language(user=None):
    """
    Decide the screen language for this page and keep it in g.lang.

    Order:  ?lang= in the address  >  the choice made at login (session)
            >  the language saved on the user account  >  Settings default  >  English
    """
    chosen = (request.args.get("lang") or "").strip().lower()
    if i18n.is_supported(chosen):
        session["lang"] = chosen
    else:
        chosen = session.get("lang")
    if not i18n.is_supported(chosen):
        chosen = user["lang"] if user is not None and "lang" in user.keys() else None
    if not i18n.is_supported(chosen):
        try:
            chosen = get_setting("default_language", i18n.DEFAULT_LANG)
        except Exception:                      # database not ready yet
            chosen = i18n.DEFAULT_LANG
    if not i18n.is_supported(chosen):
        chosen = i18n.DEFAULT_LANG
    g.lang = chosen
    return chosen


def _logged_out(message=None):
    """End this browser's login (the chosen language stays for the login page)."""
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    pick_language()
    if message:
        flash(message, "info")


def reserve_attempt(user_id):
    """
    Count a password attempt BEFORE the password is checked. False = the login is locked (too many wrong
    passwords): the password must then not be checked at all.
    Counting and locking happen in ONE update, so attempts sent at the same moment can never get more than
    MAX_LOGIN_ATTEMPTS guesses. The attempt that reaches the limit locks the login for LOCK_MINUTES; if its
    password is right, clear_attempts() opens it again. After an old lock has run out, counting starts afresh.
    """
    cfg = current_app.config
    until = (datetime.now() + timedelta(minutes=cfg["LOCK_MINUTES"])).strftime("%Y-%m-%d %H:%M:%S")
    count = "CASE WHEN locked_until IS NOT NULL THEN 1 ELSE failed_logins + 1 END"
    cur = get_db().execute(f"UPDATE users SET failed_logins = {count}, "
                           f"locked_until = CASE WHEN {count} >= ? THEN ? ELSE NULL END "
                           "WHERE id = ? AND (locked_until IS NULL OR locked_until <= ?)",
                           (cfg["MAX_LOGIN_ATTEMPTS"], until, user_id, now_str()))
    get_db().commit()
    return cur.rowcount == 1


def clear_attempts(user_id):
    """The right password was given: wrong attempts so far no longer count."""
    execute("UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?", (user_id,))


def is_locked(user_id):
    row = query("SELECT locked_until FROM users WHERE id = ?", (user_id,), one=True)
    return bool(row and row["locked_until"] and row["locked_until"] > now_str())


def remember_language(user_id, lang):
    """Save the language on the user account so it follows them to any PC/phone."""
    if i18n.is_supported(lang):
        session["lang"] = lang
        execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user_id))


@bp.before_app_request
def load_logged_in_user():
    """Runs before every request: find the user and apply idle timeout."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        pick_language()
        return None

    now = time.time()
    idle_limit = current_app.config["IDLE_TIMEOUT_MINUTES"] * 60
    if now - session.get("last_seen", now) > idle_limit:
        _logged_out(_("You were logged out after {minutes} minutes of no activity. Please log in again.",
                      minutes=current_app.config["IDLE_TIMEOUT_MINUTES"]))
        return None

    user = query(
        "SELECT u.*, c.name AS cell_name FROM users u "
        "LEFT JOIN cells c ON c.id = u.cell_id WHERE u.id = ? AND u.active = 1",
        (user_id,), one=True)
    if user is None or not can_log_in(user):     # deactivated, or no longer a login type (Supervisor)
        session.clear()
        pick_language()
        return None
    if session.get("sv", 0) != (user["session_version"] or 0):
        # the password was changed or reset after this browser logged in: it must log in again
        _logged_out(_("Your password was changed. Please log in again with the new password."))
        return None
    g.user = user
    pick_language(user)

    # Automatic background refreshes (dashboard auto-update) do NOT count as activity,
    # otherwise an open dashboard would never be logged out.
    if not request.headers.get("X-Background") and request.endpoint != "static":
        session["last_seen"] = now

    if user["must_change_password"] and request.endpoint not in _ALLOWED_DURING_PW_CHANGE:
        if request.headers.get("X-Background") or request.path.startswith("/api/"):
            # background refreshes get no data either: the page reloads and lands on Change password
            return jsonify(error=_("Please set a new password before continuing.")), 401
        if request.endpoint:
            flash(_("Please set a new password before continuing."), "warning")
            return redirect(url_for("auth.change_password"))
    return None


def _safe_next(target):
    """Only allow redirects inside this site (blocks 'open redirect' tricks)."""
    return target if is_local_url(target) else url_for("home.index")


@bp.route("/language", methods=["GET", "POST"])
def set_language():
    """
    Switch the whole site between English and Hindi.
    Used by the selector on the login page and by the menu after login.
    """
    code = (request.values.get("lang") or "").strip().lower()
    if i18n.is_supported(code):
        session["lang"] = code
        g.lang = code
        if g.get("user"):
            execute("UPDATE users SET lang = ? WHERE id = ?", (code, g.user["id"]))
    return redirect(_safe_next(request.values.get("next")))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("home.index"))
    if request.method == "POST":
        code = (request.form.get("emp_code") or "").strip()
        password = request.form.get("password") or ""
        # Language picked on the login page: applies to this page and, after a
        # successful login, to the whole portal.
        chosen_lang = (request.form.get("lang") or "").strip().lower()
        if i18n.is_supported(chosen_lang):
            session["lang"] = chosen_lang
            g.lang = chosen_lang
        else:
            chosen_lang = None
        user = query("SELECT * FROM users WHERE emp_code = ?", (code,), one=True)
        cfg = current_app.config

        locked = user is not None and not reserve_attempt(user["id"])
        # the password is checked only after the attempt was counted - and never while locked
        right = not locked and user is not None and check_password_hash(user["password_hash"], password)
        if locked:
            flash(_("Too many wrong attempts. Please try again after {minutes} minutes.",
                    minutes=cfg["LOCK_MINUTES"]), "danger")
        elif not right or not user["active"]:
            msg = _("Wrong employee code or password.")
            if right and not user["active"]:
                if user["signup_status"] == "Pending":
                    flash(_("Your sign-up is waiting for approval by Admin / Kaizen coordinator. "
                            "Please try again after it is approved."), "info")
                    return render_template("auth/login.html")
                msg = _("This account is deactivated. Please contact Admin.")
            flash(msg, "danger")
        elif not can_log_in(user):
            # old accounts of the first set-up ('employee'): Admin must give a Supervisor / HOD login
            flash(_("This old account has no login any more. Please ask Admin to give you a Supervisor "
                    "or HOD login."), "warning")
        else:
            execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login = ? WHERE id = ?",
                    (now_str(), user["id"]))
            keep_lang = chosen_lang or session.get("lang")
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["sv"] = user["session_version"] or 0
            session["last_seen"] = time.time()
            # the choice made on the login page wins; otherwise keep what the
            # user chose the last time they logged in
            lang = keep_lang if i18n.is_supported(keep_lang) else (
                user["lang"] if "lang" in user.keys() else None)
            if i18n.is_supported(lang):
                session["lang"] = lang
                g.lang = lang
                execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user["id"]))
            audit("login", "user", user["id"], user=user)
            return redirect(_safe_next(request.args.get("next")))
    return render_template("auth/login.html")


# ---------------------------------------------------------------- sign-up (closed)
@bp.route("/signup", methods=["GET", "POST"])
def signup():
    """Old links / bookmarks to the sign-up page land on the login page with an explanation."""
    if g.user:
        return redirect(url_for("home.index"))
    flash(_("Logins are given by Admin only. Please ask Admin to create your login."), "info")
    return redirect(url_for("auth.login"))


@bp.route("/logout")
def logout():
    idle = request.args.get("idle")
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang      # the login page stays in the same language
    if idle:
        flash(_("You were logged out after {minutes} minutes of no activity.",
                minutes=current_app.config["IDLE_TIMEOUT_MINUTES"]), "info")
    else:
        flash(_("You have logged out."), "info")
    return redirect(url_for("auth.login"))


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Employee asks Admin to reset the password (no e-mail needed)."""
    if request.method == "POST":
        code = (request.form.get("emp_code") or "").strip()[:40]
        note = (request.form.get("note") or "").strip()[:300]
        if not code:
            flash(_("Please enter your employee code."), "danger")
        else:
            # Saved only for a real login, and once until Admin handles it (no flood of requests).
            # The answer is the same either way, so nobody can find out which codes exist.
            execute("INSERT INTO password_requests(emp_code, note, created_at) "
                    "SELECT u.emp_code, ?, ? FROM users u WHERE u.emp_code = ? AND NOT EXISTS "
                    "(SELECT 1 FROM password_requests p WHERE p.emp_code = u.emp_code COLLATE NOCASE "
                    "AND p.status = 'Pending')", (note, now_str(), code))
            flash(_("Your request has been sent to Admin. You will get a new password from Admin."), "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/forgot.html")


@bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current_password") or ""
        new = request.form.get("new_password") or ""
        confirm = request.form.get("confirm_password") or ""
        min_len = current_app.config["MIN_PASSWORD_LENGTH"]
        # the current password counts like a password at login, so it cannot be guessed here either
        locked = not reserve_attempt(g.user["id"])
        right = not locked and check_password_hash(g.user["password_hash"], current)
        if right:
            clear_attempts(g.user["id"])
        elif locked or is_locked(g.user["id"]):
            audit("locked_out", "user", g.user["id"], {"where": "change password"})
            _logged_out()
            flash(_("Too many wrong attempts. Please try again after {minutes} minutes.",
                    minutes=current_app.config["LOCK_MINUTES"]), "danger")
            return redirect(url_for("auth.login"))
        if not right:
            flash(_("Current password is wrong."), "danger")
        elif len(new) < min_len:
            flash(_("New password must have at least {n} characters.", n=min_len), "danger")
        elif new != confirm:
            flash(_("New password and confirm password do not match."), "danger")
        elif new == current:
            flash(_("New password must be different from the current password."), "danger")
        else:
            # session_version + 1: every OTHER browser logged in as this user is logged out
            execute("UPDATE users SET password_hash = ?, must_change_password = 0, failed_logins = 0, "
                    "session_version = session_version + 1 WHERE id = ?",
                    (generate_password_hash(new), g.user["id"]))
            session["sv"] = query("SELECT session_version FROM users WHERE id = ?", (g.user["id"],), one=True)[0]
            audit("change_password", "user", g.user["id"])
            flash(_("Password changed successfully."), "success")
            return redirect(url_for("home.index"))
    return render_template("auth/change_password.html")
