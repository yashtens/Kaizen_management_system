"""
Import Excel: load the Kaizen Excel register into the portal from the browser.
  Admin      - the whole register; rows become Approved (as before).
  Supervisor - own department rows only, "add" only; rows become Submitted kaizens that wait
               for the HOD, then Admin (see kaizen_import.py).

Two steps, so nothing is saved by mistake:
  1. Upload  -> the file is checked (nothing saved) and a preview is shown:
                rows that will be added, rows already in the portal, problems.
  2. Confirm -> the same file is imported for real; an Excel report can be downloaded.

The uploaded file waits in instance/imports/ between the two steps and is
deleted after the import (or after 2 days if never confirmed).
"""
import json
import os
import re
import secrets
import time

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   send_file, url_for)

from .. import kaizen_import as ki
from ..db import get_db, query
from ..helpers import audit
from ..i18n import _
from ..permissions import IMPORT_ROLES, is_supervisor, roles_required

bp = Blueprint("imports", __name__, url_prefix="/import")

TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
KEEP_SECONDS = 2 * 24 * 3600
PREVIEW_LIMIT = 300          # problem lines shown on screen (all of them are in the Excel report)
LEVELS = ("ERROR", "WARNING", "INFO")


def _folder():
    path = os.path.join(os.path.dirname(current_app.config["UPLOAD_FOLDER"]), "imports")
    os.makedirs(path, exist_ok=True)
    return path


def _clean_old():
    folder, limit = _folder(), time.time() - KEEP_SECONDS
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        try:
            if os.path.isfile(p) and os.path.getmtime(p) < limit:
                os.remove(p)
        except OSError:
            pass


def _meta_path(token):
    return os.path.join(_folder(), f"{token}.json")


def _load_meta(token):
    if not TOKEN_RE.match(token or ""):
        abort(404)
    try:
        with open(_meta_path(token), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _claim(token):
    """
    Mark this upload as 'being imported'. Creating the lock file is one step that only ONE request can
    win (also when Confirm is clicked twice or in two tabs), so the same file is never imported twice.
    """
    try:
        os.close(os.open(os.path.join(_folder(), f"{token}.lock"), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except FileExistsError:
        return False


def _release(token):
    try:
        os.remove(os.path.join(_folder(), f"{token}.lock"))
    except OSError:
        pass


def _save_meta(token, meta):
    with open(_meta_path(token), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)


def _tr(text, **params):
    """Translate a message of the import; the {label} place-holder is a field name, so translate it too."""
    if "label" in params:
        params = dict(params, label=_(params["label"]))
    return _(text, **params)


def _options():
    mode = request.form.get("mode", "add")
    if mode not in ("add", "replace") or is_supervisor(g.user):
        mode = "add"                        # a Supervisor can never delete earlier imports
    sheet = (request.form.get("sheet") or "").strip()[:60] or ki.DEFAULT_SHEET
    try:
        header_row = int(request.form.get("header_row") or 0) or None
    except ValueError:
        header_row = None
    if header_row is not None and not 1 <= header_row <= 50:
        header_row = None
    return mode, sheet, header_row


def _run(meta, saved):
    """Import the stored file; commit when saved, else roll back. Returns the result, or None on error."""
    conn = get_db()
    try:
        sup = meta.get("supervisor_cell")
        result = ki.run(conn, os.path.join(_folder(), meta["stored"]), meta["sheet"], meta["header_row"], meta["mode"],
                        only_cell=sup, submit_by=meta["user_id"] if sup else None)
    except ki.ImportError_ as e:
        conn.rollback()
        flash(_tr(e.msg, **e.params), "danger")
        return None
    except Exception:  # noqa: BLE001 - never leave a half import behind
        conn.rollback()
        current_app.logger.exception("Excel import failed")
        flash(_("The import failed and nothing was saved. Please check the file and try again."), "danger")
        return None
    if saved:
        conn.commit()
    else:
        conn.rollback()
    return result


def _write_report(token, meta, result, saved):
    path = os.path.join(_folder(), f"{token}_report.xlsx")
    ki.report_workbook(result, meta["name"], saved, tr=_tr).save(path)


def _history():
    mine = " AND user_id = ?" if is_supervisor(g.user) else ""     # a Supervisor sees the own imports only
    rows = query("SELECT ts, user_name, details FROM audit_log WHERE action = 'import' AND entity = 'kaizen'"
                 f"{mine} ORDER BY id DESC LIMIT 8", (g.user["id"],) if mine else ())
    out = []
    for r in rows:
        try:
            d = json.loads(r["details"] or "{}")
        except ValueError:
            d = {}
        out.append({"ts": r["ts"], "by": r["user_name"] or _("Script"), "file": d.get("file", ""),
                    "imported": d.get("imported", 0), "duplicates": d.get("duplicates"), "mode": d.get("mode", "")})
    return out


def _page(**ctx):
    imported_now = query("SELECT COUNT(*) FROM kaizens WHERE imported = 1", one=True)[0]
    total_now = query("SELECT COUNT(*) FROM kaizens", one=True)[0]
    ctx.setdefault("result", None)
    ctx.setdefault("meta", None)
    ctx.setdefault("token", None)
    ctx.setdefault("done", False)
    return render_template("imports/index.html", imported_now=imported_now, total_now=total_now,
                           sup=is_supervisor(g.user),
                           history=_history(), tr=_tr, levels=LEVELS, preview_limit=PREVIEW_LIMIT,
                           default_sheet=ki.DEFAULT_SHEET, **ctx)


def _no_department():
    """A Supervisor login without a department cannot import (nothing would be allowed)."""
    if is_supervisor(g.user) and not g.user["cell_id"]:
        flash(_("Your login has no department. Please ask Admin to set it."), "danger")
        return True
    return False


@bp.route("/", methods=["GET"])
@roles_required(*IMPORT_ROLES)
def index():
    _clean_old()
    return _page()


@bp.route("/check", methods=["POST"])
@roles_required(*IMPORT_ROLES)
def check():
    """Step 1: save the upload and run the import WITHOUT saving, to show a preview."""
    _clean_old()
    if _no_department():
        return redirect(url_for(".index"))
    file = request.files.get("file")
    name = os.path.basename((file.filename if file else "") or "").strip()
    ext = os.path.splitext(name)[1].lower()
    if not file or not name:
        flash(_("Please choose the Excel file of the kaizen register."), "danger")
        return redirect(url_for(".index"))
    if ext not in ki.EXTENSIONS:
        flash(_("Please choose an Excel file (.xlsx or .xls)."), "danger")
        return redirect(url_for(".index"))
    mode, sheet, header_row = _options()
    token = secrets.token_hex(8)
    stored = f"{token}{ext}"
    file.save(os.path.join(_folder(), stored))
    meta = {"name": name[:150], "stored": stored, "mode": mode, "sheet": sheet, "header_row": header_row,
            "user_id": g.user["id"], "uploaded": time.strftime("%Y-%m-%d %H:%M:%S"),
            "supervisor_cell": g.user["cell_id"] if is_supervisor(g.user) else None}
    result = _run(meta, saved=False)
    if result is None:
        _discard(token, meta)
        return redirect(url_for(".index"))
    meta["header_row"] = result["header_row"]          # keep what was found, so step 2 reads the same rows
    meta["sheet"] = result["sheet"]
    _save_meta(token, meta)
    _write_report(token, meta, result, saved=False)
    return _page(result=result, meta=meta, token=token)


@bp.route("/confirm", methods=["POST"])
@roles_required(*IMPORT_ROLES)
def confirm():
    """Step 2: import the checked file for real."""
    token = request.form.get("token", "")
    meta = _load_meta(token)
    if meta and meta.get("done"):
        flash(_("This file has already been imported."), "info")
        return redirect(url_for(".index"))
    if meta is None or not os.path.exists(os.path.join(_folder(), meta.get("stored", ""))):
        flash(_("This upload has expired. Please upload the file again."), "warning")
        return redirect(url_for(".index"))
    if meta.get("user_id") != g.user["id"]:
        abort(403)
    if is_supervisor(g.user) and meta.get("supervisor_cell") != g.user["cell_id"]:
        abort(403)                          # department changed since the check: check the file again
    if not _claim(token):
        flash(_("This file is being imported already (Confirm was clicked twice). Please wait a moment and "
                "check the import history below."), "info")
        return redirect(url_for(".index"))
    meta = _load_meta(token)                # read again: the first click may have finished just now
    if not meta or meta.get("done"):
        flash(_("This file has already been imported."), "info")
        return redirect(url_for(".index"))
    try:
        result = _run(meta, saved=True)
    except Exception:
        _release(token)                     # not imported: the person may try again
        raise
    if result is None:
        _release(token)
        return redirect(url_for(".index"))
    audit("import", "kaizen", None, {"file": meta["name"], "imported": result["imported"],
                                     "skipped": result["skipped"], "duplicates": result["duplicates"],
                                     "deleted": result["deleted"], "mode": meta["mode"], "sheet": result["sheet"]})
    meta["done"] = True
    _save_meta(token, meta)
    _write_report(token, meta, result, saved=True)
    try:
        os.remove(os.path.join(_folder(), meta["stored"]))   # the data is in the portal now
    except OSError:
        pass
    if result["imported"] and result.get("submitted"):
        flash(_("{n} kaizens imported and sent to the HOD for approval. You find them in My Kaizens.",
                n=result["imported"]), "success")
    elif result["imported"]:
        flash(_("{n} kaizens imported. They are now in the Register and on the Dashboard.", n=result["imported"]),
              "success")
    else:
        flash(_("Nothing new to import - every row is already in the portal."), "info")
    return _page(result=result, meta=meta, token=token, done=True)


@bp.route("/cancel", methods=["POST"])
@roles_required(*IMPORT_ROLES)
def cancel():
    token = request.form.get("token", "")
    meta = _load_meta(token)
    if meta and meta.get("user_id") == g.user["id"]:
        _discard(token, meta)
    flash(_("Import cancelled. Nothing was saved."), "info")
    return redirect(url_for(".index"))


def _discard(token, meta):
    for name in (meta.get("stored", ""), f"{token}.json", f"{token}_report.xlsx", f"{token}.lock"):
        p = os.path.join(_folder(), name)
        if name and os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass


@bp.route("/report/<token>.xlsx")
@roles_required(*IMPORT_ROLES)
def report(token):
    meta = _load_meta(token)
    path = os.path.join(_folder(), f"{token}_report.xlsx")
    if meta is None or not os.path.isfile(path):
        abort(404)
    if is_supervisor(g.user) and meta.get("user_id") != g.user["id"]:
        abort(403)                          # a Supervisor gets the own reports only
    base = os.path.splitext(meta["name"])[0][:60] or "import"
    kind = "import_report" if meta.get("done") else "check_report"
    import io
    with open(path, "rb") as f:                  # read into memory, so the file is not kept open
        data = io.BytesIO(f.read())
    return send_file(data, as_attachment=True, download_name=f"{kind}_{base}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/template.xlsx")
@roles_required(*IMPORT_ROLES)
def template():
    """Blank register in the same layout as the register download (AFPL "Kaizen monitoring" sheet).
    Column K (implementation date) stays visible here so it can be filled in."""
    from ..excel import register_workbook

    buf = register_workbook([], current_app.config["COMPANY_NAME"], "Blank template", g.user["name"], show_date=True)
    return send_file(buf, as_attachment=True, download_name="AFPL_kaizen_register_template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
