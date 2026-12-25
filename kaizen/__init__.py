"""
AFPL Kaizen Portal - application factory.

create_app() builds the Flask app: loads settings, connects the database,
registers all pages (blueprints) and the security checks.
"""
import logging
import os
import secrets
import sqlite3
from datetime import timedelta
from logging.handlers import RotatingFileHandler

from flask import Flask, abort, g, render_template, request, session

from config import INSTANCE_DIR, Config


def _load_secret_key():
    """A random key that signs login cookies. Created once and kept in instance/."""
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    path = os.path.join(INSTANCE_DIR, "secret_key.txt")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def csrf_token():
    """Hidden token put in every form; stops other websites posting forms as you."""
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def _setup_error_log(app):
    """
    Unexpected errors are written to  instance/logs/portal.log  (next to the database),
    so IT can see what happened even after the server window was closed.
    Keeps 5 files of 1 MB each.
    """
    folder = os.path.join(os.path.dirname(os.path.abspath(app.config["DATABASE"])), "logs")
    try:
        os.makedirs(folder, exist_ok=True)
        handler = RotatingFileHandler(os.path.join(folder, "portal.log"), maxBytes=1_000_000, backupCount=5,
                                      encoding="utf-8", delay=True)
    except OSError:
        return                                  # a missing log must never stop the portal
    handler.setLevel(logging.WARNING)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_secret_key()
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=app.config["IDLE_TIMEOUT_MINUTES"])
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    if not app.testing:
        _setup_error_log(app)

    # ---- database
    from . import db
    db.init_app(app)

    # ---- pages
    from .auth import bp as auth_bp
    from .views.home import bp as home_bp
    from .views.kaizens import bp as kaizens_bp
    from .views.approvals import bp as approvals_bp
    from .views.register import bp as register_bp
    from .views.dashboard import bp as dashboard_bp
    from .views.reports import bp as reports_bp
    from .views.settings import bp as settings_bp
    from .views.audit import bp as audit_bp
    from .views.imports import bp as imports_bp
    from .views.team import bp as team_bp
    for bp in (auth_bp, home_bp, kaizens_bp, approvals_bp, register_bp,
               dashboard_bp, reports_bp, settings_bp, audit_bp, imports_bp, team_bp):
        app.register_blueprint(bp)

    # ---- an Employee login (given by a Supervisor) may only fill and see own kaizens.
    # Checked here for every request, so no page is forgotten - also pages added later.
    from .permissions import is_worker, worker_may_open

    @app.before_request
    def employee_pages_only():
        u = g.get("user")
        if u is not None and is_worker(u) and request.endpoint and not worker_may_open(request.endpoint):
            abort(403)

    # ---- CSRF check for every form POST
    @app.before_request
    def csrf_protect():
        if request.method == "POST" and not app.config.get("CSRF_DISABLED"):
            token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
            if not token or token != session.get("_csrf"):
                abort(400, "This form has expired. Please go back, reload the page and try again.")

    # ---- static files (CSS, scripts, logos): each link carries the file's version (?v=...), so the
    # browser may keep the file for a year and only downloads it again after it really changed.
    # This makes every page after the first one much faster on phones and factory Wi-Fi.
    static_versions = {}

    @app.url_defaults
    def static_file_version(endpoint, values):
        if endpoint != "static" or "v" in values or not values.get("filename"):
            return
        name = values["filename"]
        path = os.path.join(app.static_folder, name)
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return
        known = static_versions.get(name)
        if known is None or known[0] != mtime:
            static_versions[name] = known = (mtime, format(mtime // 1_000_000, "x"))
        values["v"] = known[1]

    # ---- standard browser protections on every page
    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")       # browser must not guess file types
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")           # no showing the portal inside other sites
        resp.headers.setdefault("Referrer-Policy", "same-origin")          # kaizen links are not sent to other sites
        if request.endpoint == "static":
            if request.args.get("v") and resp.status_code in (200, 304):
                resp.cache_control.no_cache = None
                resp.cache_control.public = True
                resp.cache_control.max_age = 31536000                      # one year: the link changes with the file
                resp.cache_control.immutable = True
        elif g.get("user") is not None and request.endpoint != "kaizens.photo":
            # Pages after login are never kept by the browser or any proxy: after "Log out" on a shared
            # shop-floor PC, the Back button cannot show the previous person's pages.
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---- values available in every template
    from . import helpers
    from . import i18n
    from .i18n import _
    from .permissions import ROLE_LABELS, has_download, is_approver, is_manager, approval_scope, waiting_for_me

    @app.context_processor
    def inject_globals():
        pending = 0
        user = g.get("user")
        if user is not None and is_approver(user):
            scope, args = approval_scope(user)
            mine, mine_args = waiting_for_me(user)          # only kaizens at this user's step
            pending = db.query(f"SELECT COUNT(*) FROM kaizens k WHERE k.status = 'Submitted'{mine}",
                               mine_args, one=True)[0]
            pending += db.query(
                "SELECT COUNT(*) FROM correction_requests cr JOIN kaizens k ON k.id = cr.kaizen_id "
                f"WHERE cr.status = 'Pending'{scope}", args, one=True)[0]
        signups = 0
        if user is not None and is_manager(user):
            signups = db.query("SELECT COUNT(*) FROM users WHERE signup_status = 'Pending'", one=True)[0]
        supervisor_name = None
        if user is not None and user["role"] == "worker" and user["supervisor_id"]:
            row = db.query("SELECT name FROM users WHERE id = ?", (user["supervisor_id"],), one=True)
            supervisor_name = row["name"] if row else None
        lang = i18n.current_lang()
        return dict(
            supervisor_name=supervisor_name,
            csrf_token=csrf_token, pending_count=pending, signup_count=signups, ROLE_LABELS=ROLE_LABELS,
            STATUS_COLOURS=helpers.STATUS_COLOURS, PQCDSM=helpers.PQCDSM,
            PQCDSM_LABELS=helpers.PQCDSM_LABELS,
            user_can_download=has_download(user), user_is_approver=is_approver(user),
            user_is_manager=is_manager(user),
            app_name=_(app.config["APP_NAME"]), company=_(app.config["COMPANY_NAME"]),
            idle_minutes=app.config["IDLE_TIMEOUT_MINUTES"],
            # --- language ---
            lang=lang, html_lang=i18n.LANGUAGES[lang]["html"],
            LANGUAGES=i18n.LANGUAGES, lang_choices=i18n.lang_choices(),
            js_strings=i18n.js_strings(),
        )

    # _("...") and gettext("...") usable in every template
    app.jinja_env.globals["_"] = _
    app.jinja_env.globals["gettext"] = _
    # label helpers that follow the chosen language
    app.jinja_env.globals["voice_typing_on"] = helpers.voice_typing_on
    app.jinja_env.globals["role_label"] = helpers.role_label
    app.jinja_env.globals["status_label"] = helpers.status_label
    app.jinja_env.globals["pq_label"] = helpers.pq_label
    app.jinja_env.globals["long_date"] = helpers.long_date

    app.jinja_env.filters["d"] = helpers.fmt_date
    app.jinja_env.filters["month"] = helpers.month_label
    app.jinja_env.filters["inr"] = helpers.fmt_inr
    app.jinja_env.filters["fylabel"] = helpers.fy_label

    # ---- friendly error pages
    def error_page(code, title, message):
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(e):
        return error_page(400, _("Request problem"), _(e.description))

    @app.errorhandler(403)
    def forbidden(_e):
        return error_page(403, _("Not allowed"),
                          _("You do not have permission to open this page or do this action."))

    @app.errorhandler(404)
    def not_found(_e):
        return error_page(404, _("Not found"), _("This page or kaizen does not exist."))

    @app.errorhandler(413)
    def too_large(_e):
        if request.path.startswith("/import"):
            return error_page(413, _("File too large"),
                              _("The Excel file is too large (limit {n} MB).",
                                n=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)))
        return error_page(413, _("File too large"),
                          _("The photos are too large. Each photo must be under 2 MB."))

    @app.errorhandler(500)
    def server_error(e):
        original = getattr(e, "original_exception", None)
        u = g.get("user")
        app.logger.error("Error on %s %s (user %s): %r", request.method, request.path,
                         u["emp_code"] if u else "-", original or e)
        busy = isinstance(original, sqlite3.OperationalError) and "locked" in str(original).lower()
        try:
            if busy:
                return error_page(503, _("The portal is busy"),
                                  _("Many people are saving at this moment. Nothing was saved - please wait "
                                    "a few seconds and try again."))
            return error_page(500, _("Something went wrong"),
                              _("The problem was recorded for IT. Please go back and try again; "
                                "if it happens again, tell the Kaizen coordinator what you were doing."))
        except Exception:  # noqa: BLE001 - even the error page failed: show plain text
            return "Something went wrong. Please go back and try again.", 500

    return app
