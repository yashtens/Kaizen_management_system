"""
Kaizen pages: Add, Edit, View, Delete, My Kaizens, Request Correction,
photo display and part-name suggestions.
"""
import math
import sqlite3

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)

from ..db import execute, get_db, query
from ..helpers import audit, diff, is_local_url, now_str, page_number, to_id, today
from ..i18n import _
from ..kaizen_service import (sheet_view, HD_STATUS_CHOICES, KAIZEN_SELECT, MAX_HD_ROWS, METRICS, PHOTO_NAME_RE,
                              find_copy_sources, like_pattern,
                              REQUIRED_FIELDS, assign_number, delete_photo, get_hd_plan, get_kaizen,
                              implementer_names, masters, metrics_labels, read_hd_plan, read_kaizen_form,
                              save_hd_plan, save_photo)
from ..permissions import (approve_locked, can_approve, can_delete, can_return, can_edit, can_request_correction, hod_done, hod_enters_own,
                           is_final_approver,
                           can_copy, can_view, is_own, is_worker, login_required, roles_required)

bp = Blueprint("kaizens", __name__)

# Fields that are kept filled after "Submit & Add Another"
STICKY_FIELDS = ["cell_id", "pillar_id", "impl_date", "owner_id", "team_members",
                 "circle_no", "cell_no", "cell_name_text", "operation", "kaizen_type"]
# Fields copied by "Copy from existing kaizen" (photos, dates, numbers are NOT copied)
COPY_FIELDS = ["cell_id", "machine_id", "part_machine", "pqcdsm", "pillar_id", "theme_id",
               "theme_other", "idea", "before_text", "after_text", "countermeasure", "benefit",
               "hd_applicable", "cost_incurred", "material_cost", "labour_cost", "cost_saved",
               "circle_no", "equipment_no", "equipment_name", "cell_no", "cell_name_text", "operation",
               "loss_no", "kaizen_type", "bench_mark", "target_text", "results_text",
               "why1", "why2", "why3", "why4", "why5", "root_cause",
               "sustain_what", "sustain_how", "sustain_frequency"] + \
              [f"{s}_{m}" for s in ("before", "after") for m, _lbl in METRICS]


def _form_values_from_row(k):
    """Turn a DB row into the dict the form template reads."""
    v = dict(k)
    v["pqcdsm"] = [x for x in (k["pqcdsm"] or "").split(",") if x]
    v["hd_rows"] = [dict(r) for r in get_hd_plan(k["id"])]
    return v


def _form_values_from_request():
    v = request.form.to_dict()
    v["pqcdsm"] = request.form.getlist("pqcdsm")
    v["hd_rows"] = read_hd_plan(request.form)
    return v


def _allowed_actions(u, k):
    """Which save buttons to show on the edit form for this kaizen."""
    acts = []
    if k is None or k["status"] == "Draft":
        acts += ["draft", "submit"]
        if k is None:
            acts.append("submit_add")
    elif k["status"] in ("Submitted", "Returned"):
        acts.append("submit")
    elif k["status"] == "Approved":
        acts.append("save")
    if k is not None and k["status"] in ("Submitted", "Returned") and can_approve(u, k):
        acts.append("approve")
    return acts


def _render_form(values, errors=None, k=None, correction=None):
    return render_template(
        "kaizen/form.html", v=values, errors=errors or {}, k=k, correction=correction,
        final_approver=is_final_approver(g.user),
        actions=_allowed_actions(g.user, k), approve_locked=k is not None and approve_locked(g.user, k), metrics=metrics_labels(), today=today().isoformat(),
        required=REQUIRED_FIELDS, hd_status_choices=HD_STATUS_CHOICES, max_hd_rows=MAX_HD_ROWS,
        worker_names=implementer_names(g.user), **masters())


def _handle_photos(errors, existing=None):
    """Save new photos / remove ticked ones. Returns dict of photo columns to update."""
    out = {}
    for side in ("before_photo", "after_photo"):
        old = existing[side] if existing is not None else None
        if request.form.get(f"remove_{side}") and old:
            out[side] = None
        name, err = save_photo(request.files.get(side))
        if err:
            errors[side] = err
        elif name:
            out[side] = name
    return out


def _changed_meanwhile(k):
    """True when the form was opened on an older version of the kaizen (someone saved it since)."""
    seen = request.form.get("row_version")
    return seen is not None and seen.strip() != str(k["row_version"])


def _edit_conflict(u, kid, correction):
    """Someone else saved this kaizen while this person was editing it: save nothing, keep what was typed."""
    fresh = get_kaizen(kid)
    flash(_("Someone else changed this kaizen while you were editing it (now: {status}). "
            "Your changes were NOT saved. Check the kaizen, then save again.", status=_(fresh["status"])), "warning")
    if not can_edit(u, fresh):
        return redirect(url_for("kaizens.view", kid=kid))
    values = _form_values_from_request()
    values.update(before_photo=fresh["before_photo"], after_photo=fresh["after_photo"])
    return _render_form(values, None, fresh, correction)


# ---------------------------------------------------------------- add
@bp.route("/kaizen/new", methods=["GET", "POST"])
@login_required
def new():
    u = g.user
    if request.method == "POST":
        action = request.form.get("action", "submit")
        if action not in ("draft", "submit", "submit_add"):
            abort(400)
        data, errors = read_kaizen_form(request.form, u, strict=(action != "draft"))
        photos = _handle_photos(errors) if not errors else {}
        if errors:
            for name in photos.values():
                delete_photo(name)
            flash(_("Please correct the fields marked in red. "
                    "(If you attached photos, please attach them again.)"), "danger")
            return _render_form(_form_values_from_request(), errors)

        data.update(photos)
        now = now_str()
        data.update(status="Draft" if action == "draft" else "Submitted", created_by=u["id"],
                    created_at=now, updated_at=now, updated_by=u["id"],
                    submitted_at=None if action == "draft" else now)
        data["copied_from_id"] = to_id(request.form.get("copied_from_id"))
        # A HOD entering a kaizen of the own department has checked it already:
        # the HOD step is done, it goes straight to Admin for the final approval.
        own_hod_step = action != "draft" and hod_enters_own(u, data.get("cell_id"))
        if own_hod_step:
            data.update(hod_approved_by=u["id"], hod_approved_at=now)

        cols = ", ".join(data.keys())
        marks = ", ".join("?" for _ in data)
        kid = execute(f"INSERT INTO kaizens ({cols}) VALUES ({marks})", tuple(data.values()), commit=False)
        save_hd_plan(kid, read_hd_plan(request.form))
        number = assign_number(kid, commit=False) if action != "draft" else None
        audit("create", "kaizen", kid, {"kaizen_no": number, "status": data["status"],
                                        "copied_from_id": data["copied_from_id"]}, commit=False)
        get_db().commit()

        if action == "draft":
            flash(_("Saved as draft. You can finish and submit it from My Kaizens."), "success")
            return redirect(url_for("kaizens.my"))
        if own_hod_step:
            flash(_("Kaizen {no} submitted. It goes straight to Admin for the final approval.", no=number), "success")
        else:
            flash(_("Kaizen {no} submitted for approval. Thank you!", no=number), "success")
        if action == "submit_add":
            session["sticky"] = {f: request.form.get(f, "") for f in STICKY_FIELDS}
            return redirect(url_for("kaizens.new", again=1))
        return redirect(url_for("kaizens.my"))

    # ---- GET: empty form with sensible defaults
    values = {"impl_date": today().isoformat(), "owner_id": u["id"], "cell_id": u["cell_id"],
              "mp_worthy": "No", "hd_applicable": 0, "hd_implemented": 0, "pqcdsm": []}
    if is_worker(u):
        values["implemented_by"] = u["name"]      # an Employee fills in their own kaizen
    sticky = session.pop("sticky", None)
    if sticky and request.args.get("again"):
        values.update({k: v for k, v in sticky.items() if v})

    # "Copy for HD" button on a kaizen page -> copy_id (the kaizen's id);
    # the "Copy from existing kaizen" box -> copy (what the person typed: kaizen no., old no., part name)
    copy_id = to_id(request.args.get("copy_id"))
    copy_ref = (request.args.get("copy") or "").strip()[:80]
    if copy_id or copy_ref:
        if copy_id:
            one_row = query(KAIZEN_SELECT + " WHERE k.id = ?", (copy_id,), one=True)
            found = [one_row] if one_row is not None and can_copy(u, one_row) else []
        else:
            found = find_copy_sources(u, copy_ref)
        if not found:
            flash(_("Kaizen '{no}' not found.", no=copy_ref or copy_id), "warning")
            values["copy_ref"] = copy_ref
        elif len(found) > 1:
            values["copy_ref"], values["copy_matches"] = copy_ref, found
            flash(_("Several kaizens match '{typed}'. Choose the one to copy.", typed=copy_ref), "info")
        else:
            src = found[0]
            for f in COPY_FIELDS:
                values[f] = src[f]
            values["pqcdsm"] = [x for x in (src["pqcdsm"] or "").split(",") if x]
            values["copied_from_id"] = src["id"]
            values["copied_from_no"] = src["kaizen_no"]
            flash(_("Details copied from {no}. Change the part/machine and date, then submit.",
                    no=src["kaizen_no"]), "info")
    return _render_form(values)


# ---------------------------------------------------------------- edit
@bp.route("/kaizen/<int:kid>/edit", methods=["GET", "POST"])
@login_required
def edit(kid):
    u, k = g.user, get_kaizen(kid)
    if request.method == "POST" and _changed_meanwhile(k) and can_view(u, k):
        # e.g. approved by the HOD while this person still had the form open
        return _edit_conflict(u, kid, None)
    if not can_edit(u, k):
        abort(403)
    correction = None
    cid = to_id(request.values.get("correction"))
    if cid:
        correction = query("SELECT cr.*, us.name AS requester FROM correction_requests cr "
                           "JOIN users us ON us.id = cr.requested_by "
                           "WHERE cr.id = ? AND cr.kaizen_id = ? AND cr.status = 'Pending'",
                           (cid, kid), one=True)

    if request.method == "POST":
        action = request.form.get("action")
        if _changed_meanwhile(k):
            return _edit_conflict(u, kid, correction)
        if action not in _allowed_actions(u, k):
            abort(403)
        data, errors = read_kaizen_form(request.form, u, existing=k, strict=(action != "draft"))
        # A HOD editing someone else's kaizen cannot move it to another department.
        if u["role"] == "hod" and not is_own(u, k):
            data["cell_id"] = k["cell_id"]
        # Approving: the (possibly changed) department must still be one this user may approve.
        if action == "approve" and not can_approve(u, {"cell_id": data["cell_id"], "status": k["status"],
                                                       "hod_approved_at": k["hod_approved_at"]}):
            errors["cell_id"] = _("You can approve kaizens of your own department only.")
        photos = _handle_photos(errors, existing=k) if not errors else {}
        if errors:
            for col, name in photos.items():
                if name:
                    delete_photo(name)
            flash(_("Please correct the fields marked in red."), "danger")
            values = _form_values_from_request()
            values.update(before_photo=k["before_photo"], after_photo=k["after_photo"])
            return _render_form(values, errors, k, correction)

        data.update(photos)
        now = now_str()
        changes = diff(k, data)
        # "Approve" by a HOD = HOD step only (still 'Submitted', now waiting for Admin);
        # by Admin / coordinator = final approval.
        hod_step = action == "approve" and not is_final_approver(u)
        new_status = {"draft": "Draft", "submit": "Submitted", "save": k["status"],
                      "approve": "Submitted" if hod_step else "Approved"}[action]
        data.update(status=new_status, updated_at=now, updated_by=u["id"])
        if action == "submit":
            data["submitted_at"] = now
            data["remarks"] = k["remarks"]          # keep coordinator remarks visible
            if k["status"] != "Submitted":           # (re)submitted: the approval chain starts again at the HOD
                data.update(hod_approved_by=None, hod_approved_at=None)
                if hod_enters_own(u, data.get("cell_id", k["cell_id"])):   # ... unless the HOD submits it
                    data.update(hod_approved_by=u["id"], hod_approved_at=now)
        if action == "approve":
            remarks = (request.form.get("remarks") or "").strip()[:1000] or k["remarks"]
            if hod_step:
                data.update(hod_approved_by=u["id"], hod_approved_at=now, remarks=remarks)
                if k["status"] != "Submitted":
                    data["submitted_at"] = now
            else:
                data.update(approved_by=u["id"], approved_at=now, remarks=remarks)
        if new_status != k["status"]:
            changes["status"] = [k["status"], new_status]

        sets = ", ".join(f"{c} = ?" for c in data)
        # Saved only if nobody else saved this kaizen since it was read (same row_version)
        cur = get_db().execute(f"UPDATE kaizens SET {sets}, row_version = row_version + 1 "
                               "WHERE id = ? AND row_version = ?", (*data.values(), kid, k["row_version"]))
        if cur.rowcount != 1:
            get_db().rollback()
            for col, name in photos.items():
                if name:
                    delete_photo(name)
            return _edit_conflict(u, kid, correction)
        save_hd_plan(kid, read_hd_plan(request.form))
        number = assign_number(kid, commit=False) if new_status != "Draft" else k["kaizen_no"]
        audit(("hod_approve" if hod_step else "approve") if action == "approve" else "edit", "kaizen", kid,
              {"kaizen_no": number, "changes": changes,
               "correction_request": correction["id"] if correction else None}, commit=False)
        if correction is not None and action in ("save", "approve", "submit"):
            execute("UPDATE correction_requests SET status = 'Done', handled_by = ?, handled_at = ?, "
                    "remarks = ? WHERE id = ? AND status = 'Pending'",
                    (u["id"], now, (request.form.get("remarks") or "Corrected").strip()[:500], correction["id"]),
                    commit=False)
        get_db().commit()
        # Delete replaced/removed photo files only after the database is saved.
        for col in ("before_photo", "after_photo"):
            if col in photos and k[col]:
                delete_photo(k[col])

        flash({"draft": _("Draft saved."),
               "submit": _("Kaizen {no} submitted.", no=number),
               "save": _("Kaizen {no} updated.", no=number),
               "approve": _("Kaizen {no} approved by HOD and sent to Admin for final approval.", no=number)
               if hod_step else _("Kaizen {no} approved.", no=number)}[action], "success")
        if action == "approve" or correction is not None:
            return redirect(url_for("approvals.queue"))
        return redirect(url_for("kaizens.view", kid=kid))

    return _render_form(_form_values_from_row(k), None, k, correction)


# ---------------------------------------------------------------- view / delete
@bp.route("/kaizen/<int:kid>")
@login_required
def view(kid):
    u, k = g.user, get_kaizen(kid)
    if not can_view(u, k):
        abort(403)
    corrections = query("SELECT cr.*, us.name AS requester, h.name AS handler FROM correction_requests cr "
                        "JOIN users us ON us.id = cr.requested_by LEFT JOIN users h ON h.id = cr.handled_by "
                        "WHERE cr.kaizen_id = ? ORDER BY cr.id DESC", (kid,))
    history = query("SELECT ts, user_name, action FROM audit_log WHERE entity = 'kaizen' AND entity_id = ? "
                    "ORDER BY id DESC LIMIT 20", (str(kid),))
    hd_rows = get_hd_plan(kid)
    return render_template(
        "kaizen/view.html", k=k, metrics=metrics_labels(), corrections=corrections, history=history,
        hd_rows=hd_rows, s=sheet_view(k, hd_rows),
        can_edit=can_edit(u, k), can_delete=can_delete(u, k),
        can_approve=can_approve(u, k) and k["status"] == "Submitted",
        approve_locked=approve_locked(u, k), can_return=can_return(u, k) and k["status"] == "Submitted",
        final_approver=is_final_approver(u), hod_done=hod_done(k),
        can_correct=can_request_correction(u, k)
        and not any(c["status"] == "Pending" for c in corrections))


@bp.route("/kaizen/<int:kid>/sheet")
@login_required
def sheet(kid):
    """The kaizen on the company's KAIZEN IDEA SHEET (form F/AFPL/QAS/48, same layout as the Excel sheet),
    one A4 landscape page. ?print=1 opens the print window at once (the "Print sheet" button)."""
    u, k = g.user, get_kaizen(kid)
    if not can_view(u, k):
        abort(403)
    hd_rows = get_hd_plan(kid)
    return render_template("kaizen/sheet.html", k=k, s=sheet_view(k, hd_rows), auto_print=request.args.get("print") == "1")


MAX_BULK_DELETE = 500


def _delete_kaizen(k, only_draft=False):
    """Delete one kaizen (its HD plan and correction requests go with it) and log it. Does not commit.
    only_draft: delete only while it is still a draft (it may have been submitted in another tab
    a moment ago). Returns False when nothing was deleted."""
    snapshot = {key: k[key] for key in k.keys() if key not in ("before_photo", "after_photo")}
    cur = get_db().execute("DELETE FROM kaizens WHERE id = ?" + (" AND status = 'Draft'" if only_draft else ""),
                           (k["id"],))
    if cur.rowcount != 1:
        return False
    audit("delete", "kaizen", k["id"], snapshot, commit=False)
    return True


def _back(default):
    """Go back to the page the user came from (only pages of this portal), else to default."""
    nxt = request.form.get("next") or ""
    return redirect(nxt if is_local_url(nxt) else default)


@bp.route("/kaizen/<int:kid>/delete", methods=["POST"])
@login_required
def delete(kid):
    k = get_kaizen(kid)
    if not can_delete(g.user, k):
        abort(403)
    if not _delete_kaizen(k, only_draft=g.user["role"] != "admin"):
        get_db().rollback()
        flash(_("This kaizen is no longer a draft, so it was not deleted."), "warning")
        return _back(url_for("kaizens.my"))
    get_db().commit()
    delete_photo(k["before_photo"])
    delete_photo(k["after_photo"])
    flash(_("Kaizen {no} deleted.", no=k["kaizen_no"] or _("(draft)")), "success")
    return _back(url_for("kaizens.my"))


@bp.route("/kaizen/bulk-delete", methods=["POST"])
@roles_required("admin")
def bulk_delete():
    """Admin: delete the kaizens ticked in the Register."""
    ids = []
    for v in request.form.getlist("ids")[:MAX_BULK_DELETE]:
        kid = to_id(v)
        if kid and kid not in ids:
            ids.append(kid)
    if not ids:
        flash(_("Tick at least one kaizen to delete."), "warning")
        return _back(url_for("register.index"))
    rows = query(f"SELECT * FROM kaizens WHERE id IN ({','.join('?' for _ in ids)})", ids)
    photos, deleted = [], 0
    for k in rows:
        if _delete_kaizen(k):                  # False: deleted by someone else a moment ago
            deleted += 1
            photos += [k["before_photo"], k["after_photo"]]
    get_db().commit()
    for name in photos:
        delete_photo(name)
    flash(_("{n} kaizens deleted.", n=deleted), "success")
    return _back(url_for("register.index"))


# ---------------------------------------------------------------- my kaizens
@bp.route("/my")
@login_required
def my():
    u = g.user
    status = request.args.get("status", "")
    page = page_number(request.args.get("page"))
    where, params = "(k.owner_id = ? OR k.created_by = ?)", [u["id"], u["id"]]
    if status in ("Draft", "Submitted", "Returned", "Approved"):
        where += " AND k.status = ?"
        params.append(status)
    counts = {r["status"]: r["n"] for r in query(
        "SELECT status, COUNT(*) AS n FROM kaizens k WHERE (k.owner_id = ? OR k.created_by = ?) GROUP BY status",
        (u["id"], u["id"]))}
    total = query(f"SELECT COUNT(*) FROM kaizens k WHERE {where}", params, one=True)[0]
    size = current_app.config["PAGE_SIZE"]
    rows = query(
        f"SELECT x.*, (SELECT COUNT(*) FROM correction_requests cr WHERE cr.kaizen_id = x.id "
        f"AND cr.status = 'Pending') AS pending_corrections FROM ({KAIZEN_SELECT} WHERE {where} "
        f"ORDER BY IFNULL(k.updated_at, k.created_at) DESC, k.id DESC LIMIT ? OFFSET ?) x",
        params + [size, (page - 1) * size])
    return render_template("kaizen/my.html", rows=rows, status=status, counts=counts, page=page,
                           pages=max(math.ceil(total / size), 1), total=total,
                           can_edit=lambda k: can_edit(u, k),
                           can_correct=lambda k: can_request_correction(u, k))


# ---------------------------------------------------------------- correction request
@bp.route("/kaizen/<int:kid>/correction", methods=["GET", "POST"])
@login_required
def correction(kid):
    u, k = g.user, get_kaizen(kid)
    if not can_request_correction(u, k):
        abort(403)
    pending = query("SELECT id FROM correction_requests WHERE kaizen_id = ? AND status = 'Pending'",
                    (kid,), one=True)
    if pending:
        flash(_("A correction request for this kaizen is already waiting for the coordinator."), "info")
        return redirect(url_for("kaizens.view", kid=kid))
    if request.method == "POST":
        text = (request.form.get("request_text") or "").strip()
        if len(text) < 5:
            flash(_("Please write clearly what must be corrected."), "danger")
        else:
            try:
                cid = execute("INSERT INTO correction_requests(kaizen_id, requested_by, request_text, created_at) "
                              "VALUES (?, ?, ?, ?)", (kid, u["id"], text[:2000], now_str()), commit=False)
            except sqlite3.IntegrityError:          # sent twice at the same moment: one request is enough
                get_db().rollback()
                flash(_("A correction request for this kaizen is already waiting for the coordinator."), "info")
                return redirect(url_for("kaizens.view", kid=kid))
            audit("correction_request", "kaizen", kid, {"request_id": cid, "text": text[:2000]}, commit=False)
            get_db().commit()
            flash(_("Correction request sent to the Kaizen coordinator."), "success")
            return redirect(url_for("kaizens.view", kid=kid))
    return render_template("kaizen/correction.html", k=k)


# ---------------------------------------------------------------- photos & suggestions
@bp.route("/photo/<name>")
@login_required
def photo(name):
    if not PHOTO_NAME_RE.match(name):
        abort(404)
    resp = send_from_directory(current_app.config["UPLOAD_FOLDER"], name, max_age=86400)
    resp.cache_control.public = False           # company photos: this browser only, never a shared cache
    resp.cache_control.private = True
    return resp


@bp.route("/api/parts")
@login_required
def part_suggestions():
    """Part / machine names typed earlier, for the suggestion list while typing."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    # Only submitted/approved kaizens (and the user's own drafts) - other people's drafts stay private.
    rows = query("SELECT part_machine, COUNT(*) AS n FROM kaizens WHERE part_machine LIKE ? "
                 "AND (status <> 'Draft' OR owner_id = ? OR created_by = ?) "
                 "GROUP BY part_machine COLLATE NOCASE ORDER BY n DESC LIMIT 15",
                 (f"%{q}%", g.user["id"], g.user["id"]))
    return jsonify([r["part_machine"] for r in rows])


@bp.route("/api/kaizen-search")
@login_required
def kaizen_search():
    """
    Kaizens for the search box (Ctrl+K) and, with ?for=copy, for the 'Copy from existing kaizen' box.
    Search box: approved kaizens (an Employee login: only their own - the results open the kaizen page).
    Copy box: approved kaizens for everyone (also an Employee) plus the person's own kaizens.
    """
    q = (request.args.get("q") or "").strip()[:80]
    if len(q) < 2:
        return jsonify([])
    me = (g.user["id"], g.user["id"])
    if request.args.get("for") == "copy":
        scope, scope_args = ("(k.status = 'Approved' OR (k.status <> 'Draft' AND "
                             "(k.owner_id = ? OR k.created_by = ?)))", me)
    elif is_worker(g.user):
        scope, scope_args = "k.status = 'Approved' AND (k.owner_id = ? OR k.created_by = ?)", me
    else:
        scope, scope_args = "k.status = 'Approved'", ()
    like = like_pattern(q)
    rows = query("SELECT k.id, k.kaizen_no, k.legacy_no, k.part_machine, c.name AS cell FROM kaizens k "
                 f"LEFT JOIN cells c ON c.id = k.cell_id WHERE {scope} AND "
                 "(k.kaizen_no LIKE ? ESCAPE '\\' OR k.part_machine LIKE ? ESCAPE '\\' "
                 " OR k.idea LIKE ? ESCAPE '\\' OR k.legacy_no = ?) "
                 "ORDER BY k.id DESC LIMIT 15", scope_args + (like, like, like, q))
    return jsonify([dict(r) for r in rows])
