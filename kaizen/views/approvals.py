"""
Approval Queue (HOD / Kaizen coordinator / Admin):
new submissions + correction requests. Approve, Return with remarks,
Edit & approve, Bulk approve.

Two-step approval (see permissions.py):
  HOD (department super) approves first -> the kaizen waits for Admin / coordinator ->
  final approval makes it 'Approved'. Admin can NOT approve before the HOD (the button is greyed
  out), except in a department that has no active HOD login.
  Returning at any step sends it back to the employee; on resubmit it starts again at the HOD.
"""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..db import get_db, query
from ..helpers import audit, is_local_url, now_str, to_id
from ..i18n import _


def _back(default_endpoint="approvals.queue"):
    """Where to go after an action: the 'back' form field if it is a page of this site."""
    target = request.form.get("back") or ""
    return target if is_local_url(target) else url_for(default_endpoint)
from ..kaizen_service import KAIZEN_SELECT, assign_number, get_kaizen
from ..permissions import (APPROVER_ROLES, HOD_EXISTS_SQL, approval_scope, approve_locked, can_approve,
                           can_return, hod_done, is_final_approver, roles_required, waiting_for_me)

bp = Blueprint("approvals", __name__, url_prefix="/approvals")

# At most this many kaizens per list on the page, oldest first (they are handled first anyway).
# A big backlog - e.g. a Supervisor importing an old register - would otherwise make a page of
# many MB that is slow to open, above all on a phone. The rest move up as these are handled.
QUEUE_LIMIT = 100


@bp.route("/")
@roles_required(*APPROVER_ROLES)
def queue():
    scope, args = approval_scope(g.user)
    mine, mine_args = waiting_for_me(g.user)
    pending = query(KAIZEN_SELECT + f" WHERE k.status = 'Submitted'{mine} "
                    "ORDER BY k.submitted_at, k.id LIMIT ?", (*mine_args, QUEUE_LIMIT))
    pending_total = query(f"SELECT COUNT(*) FROM kaizens k WHERE k.status = 'Submitted'{mine}", mine_args,
                          one=True)[0] if len(pending) == QUEUE_LIMIT else len(pending)
    # Admin / coordinator also see the kaizens still waiting for their HOD (Approve greyed out until the HOD approves)
    at_hod, at_hod_total = [], 0
    if is_final_approver(g.user):
        not_mine = f" AND k.hod_approved_at IS NULL AND NOT ({mine[5:]})"
        at_hod = query(KAIZEN_SELECT + f" WHERE k.status = 'Submitted'{not_mine} ORDER BY k.submitted_at, k.id LIMIT ?",
                       (*mine_args, QUEUE_LIMIT))
        at_hod_total = query(f"SELECT COUNT(*) FROM kaizens k WHERE k.status = 'Submitted'{not_mine}", mine_args,
                             one=True)[0] if len(at_hod) == QUEUE_LIMIT else len(at_hod)
    corrections = query(
        "SELECT cr.*, k.kaizen_no, k.part_machine, k.idea, c.name AS cell_name, us.name AS requester "
        "FROM correction_requests cr JOIN kaizens k ON k.id = cr.kaizen_id "
        "LEFT JOIN cells c ON c.id = k.cell_id JOIN users us ON us.id = cr.requested_by "
        f"WHERE cr.status = 'Pending'{scope} ORDER BY cr.created_at", args)
    hod_cells = {r["cell_id"] for r in query("SELECT DISTINCT cell_id FROM users WHERE role = 'hod' AND active = 1 "
                                             "AND cell_id IS NOT NULL")}
    return render_template("approvals/queue.html", pending=pending, at_hod=at_hod, corrections=corrections,
                           final=is_final_approver(g.user), hod_cells=hod_cells, pending_total=pending_total,
                           at_hod_total=at_hod_total, queue_limit=QUEUE_LIMIT)


def _already_handled():
    return _("Someone else handled this kaizen just now. Nothing was changed - please check it again.")


def _changed_meanwhile(no):
    return _("Kaizen {no} was changed after you opened it. Nothing was saved - please check the new "
             "details and try again.", no=no)


def _seen_version(field="rv"):
    """row_version of the kaizen as the approver saw it on the page (None = not sent)."""
    v = (request.form.get(field) or "").strip()
    return int(v) if v.isdigit() else None


def _same_step(k):
    """Still waiting at the step this user acts on - then a newer row_version means the content was edited
    (and not that another approver already handled it)."""
    return k["status"] == "Submitted" and (is_final_approver(g.user) or k["hod_approved_at"] is None)


def _version_sql(version):
    """Extra UPDATE condition: act only on the version the approver saw, never on newer, unseen content."""
    return ("", ()) if version is None else (" AND row_version = ?", (version,))


def _approve(k, remarks, now, version=None):
    """
    Approve one kaizen at the step this user acts on:
      HOD             -> HOD step done, the kaizen now waits for Admin (status stays 'Submitted').
      Admin / coord.  -> final approval, status 'Approved' - only after the HOD step (or no HOD in the dept).
    The UPDATEs only work while the kaizen is still at that step, so when two approvers press
    Approve at the same moment only the first one counts.
    version: the row_version shown to the approver - if the kaizen was edited since, nothing is approved.
    Returns ("hod" | "final", kaizen number), or None when someone else was first (nothing changed).
    """
    v_sql, v_args = _version_sql(version)
    if not is_final_approver(g.user):
        cur = get_db().execute(
            "UPDATE kaizens SET hod_approved_by = ?, hod_approved_at = ?, remarks = COALESCE(?, remarks), "
            "updated_at = ?, updated_by = ?, row_version = row_version + 1 "
            "WHERE id = ? AND status = 'Submitted' AND hod_approved_at IS NULL" + v_sql,
            (g.user["id"], now, remarks or None, now, g.user["id"], k["id"], *v_args))
        if cur.rowcount != 1:
            return None
        audit("hod_approve", "kaizen", k["id"], {"kaizen_no": k["kaizen_no"], "step": "HOD approved - waiting for Admin",
                                                 "remarks": remarks}, commit=False)
        return "hod", k["kaizen_no"]
    cur = get_db().execute(
        "UPDATE kaizens SET status = 'Approved', approved_by = ?, approved_at = ?, "
        "remarks = COALESCE(?, remarks), updated_at = ?, updated_by = ?, row_version = row_version + 1 "
        "WHERE id = ? AND status = 'Submitted' "
        # checked again inside the UPDATE, so Admin can never get ahead of the HOD
        f"AND (hod_approved_at IS NOT NULL OR NOT {HOD_EXISTS_SQL.format(a='kaizens')})" + v_sql,
        (g.user["id"], now, remarks or None, now, g.user["id"], k["id"], *v_args))
    if cur.rowcount != 1:
        return None
    number = assign_number(k["id"], commit=False)
    audit("approve", "kaizen", k["id"], {"kaizen_no": number, "status": [k["status"], "Approved"],
                                         "on_behalf_of_hod": not hod_done(k), "remarks": remarks}, commit=False)
    return "final", number


@bp.route("/<int:kid>/approve", methods=["POST"])
@roles_required(*APPROVER_ROLES)
def approve(kid):
    k = get_kaizen(kid)
    if k["status"] == "Submitted" and approve_locked(g.user, k):
        flash(_("Kaizen {no} is still waiting for the HOD. Admin can approve it after the HOD has approved.",
                no=k["kaizen_no"]), "warning")
        return redirect(_back())
    if not can_approve(g.user, k) or k["status"] != "Submitted":
        abort(403)
    seen = _seen_version()
    if seen is not None and seen != k["row_version"] and _same_step(k):
        flash(_changed_meanwhile(k["kaizen_no"]), "warning")
        return redirect(_back())
    done = _approve(k, (request.form.get("remarks") or "").strip()[:1000], now_str(), seen)
    if done is None:
        get_db().rollback()
        now_k = get_kaizen(kid)
        if seen is not None and now_k["row_version"] != seen and _same_step(now_k):
            flash(_changed_meanwhile(k["kaizen_no"]), "warning")
            return redirect(_back())
        if now_k["status"] == "Submitted" and approve_locked(g.user, now_k):
            flash(_("Kaizen {no} is still waiting for the HOD. Admin can approve it after the HOD has approved.",
                    no=k["kaizen_no"]), "warning")
            return redirect(_back())
        flash(_already_handled(), "warning")
        return redirect(_back())
    get_db().commit()
    step, number = done
    if step == "hod":
        flash(_("Kaizen {no} approved by HOD and sent to Admin for final approval.", no=number), "success")
    else:
        flash(_("Kaizen {no} approved.", no=number), "success")
    return redirect(_back())


@bp.route("/<int:kid>/return", methods=["POST"])
@roles_required(*APPROVER_ROLES)
def return_kaizen(kid):
    k = get_kaizen(kid)
    if not can_return(g.user, k) or k["status"] != "Submitted":
        abort(403)
    remarks = (request.form.get("remarks") or "").strip()[:1000]
    if not remarks:
        flash(_("Please write remarks so the employee knows what to correct."), "danger")
        return redirect(_back())
    now = now_str()
    seen = _seen_version()
    v_sql, v_args = _version_sql(seen)
    # Returned at any step: the HOD step is cleared, so a resubmitted kaizen starts again at the HOD.
    # A HOD may only return while it is still at the HOD step.
    step_sql = "" if is_final_approver(g.user) else " AND hod_approved_at IS NULL"
    cur = get_db().execute("UPDATE kaizens SET status = 'Returned', remarks = ?, hod_approved_by = NULL, "
                           "hod_approved_at = NULL, updated_at = ?, updated_by = ?, row_version = row_version + 1 "
                           f"WHERE id = ? AND status = 'Submitted'{step_sql}{v_sql}",
                           (remarks, now, g.user["id"], kid, *v_args))
    if cur.rowcount != 1:
        get_db().rollback()
        now_k = get_kaizen(kid)
        if seen is not None and now_k["status"] == "Submitted" and now_k["row_version"] != seen:
            flash(_changed_meanwhile(k["kaizen_no"]), "warning")
        else:
            flash(_already_handled(), "warning")
        return redirect(_back())
    audit("return", "kaizen", kid, {"kaizen_no": k["kaizen_no"], "status": [k["status"], "Returned"],
                                    "remarks": remarks}, commit=False)
    get_db().commit()
    flash(_("Kaizen {no} returned for correction.", no=k["kaizen_no"]), "info")
    return redirect(_back())


@bp.route("/bulk-approve", methods=["POST"])
@roles_required(*APPROVER_ROLES)
def bulk_approve():
    ids = [i for i in (to_id(x) for x in request.form.getlist("ids")) if i]
    if not ids:
        flash(_("Tick at least one kaizen to approve."), "warning")
        return redirect(url_for("approvals.queue"))
    now, done, sent, skipped, changed = now_str(), 0, 0, 0, 0
    for kid in ids:
        k = query(KAIZEN_SELECT + " WHERE k.id = ?", (kid,), one=True)
        if k is None or k["status"] != "Submitted" or not can_approve(g.user, k):
            skipped += 1
            continue
        seen = _seen_version(f"rv_{kid}")         # the version shown in the queue when it was ticked
        res = _approve(k, "", now, seen)
        if res is None:
            if seen is not None and seen != k["row_version"] and _same_step(k):
                changed += 1
            else:
                skipped += 1
            continue
        if res[0] == "hod":
            sent += 1
        else:
            done += 1
    get_db().commit()
    msg = _("{n} kaizen(s) approved and sent to Admin for final approval.", n=sent) if sent else \
        _("{n} kaizen(s) approved.", n=done)
    flash(msg + (" " + _("{n} skipped (not allowed or already handled).", n=skipped) if skipped else ""),
          "success")
    if changed:
        flash(_("{n} kaizen(s) were changed after you opened this page and were NOT approved - please "
                "check them again.", n=changed), "warning")
    return redirect(url_for("approvals.queue"))


# ---------------------------------------------------------------- correction requests
def _get_correction(cid):
    cr = query("SELECT cr.*, k.cell_id, k.owner_id, k.created_by, k.status AS k_status, k.kaizen_no "
               "FROM correction_requests cr JOIN kaizens k ON k.id = cr.kaizen_id WHERE cr.id = ?",
               (cid,), one=True)
    if cr is None:
        abort(404)
    if cr["status"] != "Pending" or not can_approve(g.user, {"cell_id": cr["cell_id"]}):
        abort(403)
    return cr


@bp.route("/correction/<int:cid>/reject", methods=["POST"])
@roles_required(*APPROVER_ROLES)
def reject_correction(cid):
    cr = _get_correction(cid)
    remarks = (request.form.get("remarks") or "").strip()[:500]
    if not remarks:
        flash(_("Please write the reason for rejecting the correction."), "danger")
        return redirect(url_for("approvals.queue"))
    cur = get_db().execute("UPDATE correction_requests SET status = 'Rejected', handled_by = ?, handled_at = ?, "
                           "remarks = ? WHERE id = ? AND status = 'Pending'", (g.user["id"], now_str(), remarks, cid))
    if cur.rowcount != 1:
        get_db().rollback()
        flash(_("Someone else handled this correction request just now."), "warning")
        return redirect(url_for("approvals.queue"))
    audit("correction_rejected", "kaizen", cr["kaizen_id"], {"request_id": cid, "remarks": remarks},
          commit=False)
    get_db().commit()
    flash(_("Correction request for {no} rejected.", no=cr["kaizen_no"]), "info")
    return redirect(url_for("approvals.queue"))
