"""
auth.py - Login, logout, forgot password, change password and the
30-minute idle auto-logout.
"""
import time
from datetime import datetime, timedelta

from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import i18n
from .db import execute, get_setting, query
from .helpers import audit, now_str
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
        lang = session.get("lang")
        session.clear()
        if lang:
            session["lang"] = lang       # keep the chosen language on the login page
        pick_language()
        flash(_("You were logged out after {minutes} minutes of no activity. Please log in again.",
                minutes=current_app.config["IDLE_TIMEOUT_MINUTES"]), "info")
        return None

    user = query(
        "SELECT u.*, c.name AS cell_name FROM users u "
        "LEFT JOIN cells c ON c.id = u.cell_id WHERE u.id = ? AND u.active = 1",
        (user_id,), one=True)
    if user is None or not can_log_in(user):     # deactivated, or no longer a login type (Supervisor)
        session.clear()
        pick_language()
        return None
    g.user = user
    pick_language(user)

    # Automatic background refreshes (dashboard auto-update) do NOT count as activity,
    # otherwise an open dashboard would never be logged out.
    if not request.headers.get("X-Background") and request.endpoint != "static":
        session["last_seen"] = now

    if user["must_change_password"] and request.endpoint not in _ALLOWED_DURING_PW_CHANGE:
        if request.endpoint and not request.headers.get("X-Background"):
            flash(_("Please set a new password before continuing."), "warning")
            return redirect(url_for("auth.change_password"))
    return None


def _safe_next(target):
    """Only allow redirects inside this site (blocks 'open redirect' tricks)."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("home.index")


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

        if user and user["locked_until"] and user["locked_until"] > now_str():
            flash(_("Too many wrong attempts. Please try again after {minutes} minutes.",
                    minutes=cfg["LOCK_MINUTES"]), "danger")
        elif user is None or not user["active"] or not check_password_hash(user["password_hash"], password):
            if user:
                fails = user["failed_logins"] + 1
                locked = None
                if fails >= cfg["MAX_LOGIN_ATTEMPTS"]:
                    locked = (datetime.now() + timedelta(minutes=cfg["LOCK_MINUTES"])).strftime("%Y-%m-%d %H:%M:%S")
                    fails = 0
                execute("UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                        (fails, locked, user["id"]))
            msg = _("Wrong employee code or password.")
            if user and not user["active"] and check_password_hash(user["password_hash"], password):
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
            keep_lang = chosen_lang or session.get("lang")
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["last_seen"] = time.time()
            # the choice made on the login page wins; otherwise keep what the
            # user chose the last time they logged in
            lang = keep_lang if i18n.is_supported(keep_lang) else (
                user["lang"] if "lang" in user.keys() else None)
            if i18n.is_supported(lang):
                session["lang"] = lang
                g.lang = lang
                execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user["id"]))
            execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login = ? WHERE id = ?",
                    (now_str(), user["id"]))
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
        code = (request.form.get("emp_code") or "").strip()
        note = (request.form.get("note") or "").strip()[:300]
        if not code:
            flash(_("Please enter your employee code."), "danger")
        else:
            execute("INSERT INTO password_requests(emp_code, note, created_at) VALUES (?, ?, ?)",
                    (code, note, now_str()))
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
        if not check_password_hash(g.user["password_hash"], current):
            flash(_("Current password is wrong."), "danger")
        elif len(new) < min_len:
            flash(_("New password must have at least {n} characters.", n=min_len), "danger")
        elif new != confirm:
            flash(_("New password and confirm password do not match."), "danger")
        elif new == current:
            flash(_("New password must be different from the current password."), "danger")
        else:
            execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
                    (generate_password_hash(new), g.user["id"]))
            audit("change_password", "user", g.user["id"])
            flash(_("Password changed successfully."), "success")
            return redirect(url_for("home.index"))
    return render_template("auth/change_password.html")
