"""
permissions.py - WHO may do WHAT. Every page checks these functions on the
server, so hiding a button in the browser is never the only protection.

Logins: THREE TYPES, and only Admin gives them out (no self sign-up).
  Admin      - everything, whole plant; final approval; creates / removes every login.
  HOD        - "department super admin": enters kaizens and gives the first approval
               for the own department.
  Supervisor - (added 2026-12-23) fills kaizens of the OWN department only. Sees Home, New kaizen,
               My Kaizens, Register, Dashboard, Reports (own department) and Import Excel
               (own department rows, sent to the HOD - never approved straight away). No approvals.
  Employee   - (added 2026-12-23) a shop-floor employee working under ONE Supervisor. Only that
               Supervisor gives the login (menu "Employees"); Admin can edit, move or delete it.
               An Employee only fills kaizens and sees their OWN kaizens (Home, New kaizen,
               My Kaizens) - no Register, Dashboard, Reports or anybody else's data.
               Their kaizens go the normal way: HOD of the department first, then Admin.
  Stored role values: 'employee' (= Supervisor; 'employee' was the Supervisor role from the start),
  'worker' (= Employee login), 'hod', 'admin'.
    'coordinator' = old plant-wide account, works like Admin, not offered for new logins.

Approval chain for a submitted kaizen (status stays 'Submitted' until the last step):
  1. HOD = "department super" of the kaizen's department approves first (own department only).
  2. Admin / Kaizen coordinator gives the final approval -> status 'Approved'.
  Admin can NOT approve before the HOD (decided by the plant, 2026-12-23): until the HOD has
  approved, Admin sees the Approve button greyed out; after it, a green "HOD approved" tick.
  Only exception: a department with no active HOD login - the kaizen then waits for Admin,
  who approves it straight away (otherwise it could never be approved).
  Admin may still Return a kaizen at any step.
"""
from functools import wraps

from flask import abort, g, redirect, request, url_for, jsonify

from .db import query
from .i18n import _

ROLE_LABELS = {
    "employee": "Supervisor",                 # stored as 'employee' (see above)
    "worker": "Employee",                     # Employee login, given by a Supervisor
    "hod": "HOD (Department super admin)",
    "coordinator": "Kaizen coordinator",      # old accounts only - not offered for new logins
    "admin": "Admin",
}
SUPERVISOR = "employee"                       # stored role value of a Supervisor login
WORKER = "worker"                             # stored role value of an Employee login
LOGIN_TYPES = (SUPERVISOR, "hod", "admin")    # roles Admin gives on the Logins page (Employees: by their Supervisor)
LOGIN_ROLES = (SUPERVISOR, WORKER, "hod", "coordinator", "admin")  # roles allowed to log in (coordinator: old accounts)
DEPT_ROLES = (SUPERVISOR, "hod")              # these logins belong to one department
OWN_DEPT_ENTRY = (SUPERVISOR, WORKER)         # kaizens always of the login's own department
IMPORT_ROLES = ("admin", SUPERVISOR)          # may use Import Excel (a Supervisor: own department only)
APPROVER_ROLES = ("hod", "coordinator", "admin")
MANAGER_ROLES = ("coordinator", "admin")      # plant-wide rights, final approval

# SQL: the kaizen's department has at least one active HOD (otherwise step 1 is waiting for Admin)
HOD_EXISTS_SQL = ("EXISTS (SELECT 1 FROM users hx WHERE hx.role = 'hod' AND hx.active = 1 "
                  "AND hx.cell_id = {a}.cell_id)")


# Pages an Employee login may open; everything else answers "Not allowed" (checked for every
# request in create_app, so a typed address cannot reach the Register, Dashboard, reports...).
WORKER_ENDPOINTS = {"home.index", "kaizens.new", "kaizens.edit", "kaizens.view", "kaizens.my",
                    "kaizens.delete", "kaizens.correction", "kaizens.photo", "kaizens.sheet", "kaizens.part_suggestions",
                    "kaizens.kaizen_search", "static"}


def worker_may_open(endpoint):
    return endpoint in WORKER_ENDPOINTS or endpoint.startswith("auth.")


# ---------------------------------------------------------------- decorators
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            if request.headers.get("X-Background") or request.path.startswith("/api/"):
                return jsonify(error=_("Session expired. Please log in again.")), 401
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def download_required(view):
    """Blocks export/download URLs for users without download permission."""
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not has_download(g.user):
            abort(403)
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------- simple checks
def can_log_in(u):
    """Supervisor, HOD and Admin logins (and old coordinator accounts) may use the portal."""
    return u is not None and u["role"] in LOGIN_ROLES


def hod_enters_own(u, cell_id):
    """A HOD submitting a kaizen of the own department: the HOD step is done by submitting."""
    return u is not None and u["role"] == "hod" and bool(u["cell_id"]) and u["cell_id"] == cell_id


def is_supervisor(u):
    return u is not None and u["role"] == SUPERVISOR


def is_worker(u):
    """Employee login (works under a Supervisor): fills and sees own kaizens only."""
    return u is not None and u["role"] == WORKER


def is_team_kaizen(u, k):
    """A kaizen entered by one of this Supervisor's Employee logins."""
    return (is_supervisor(u) and "owner_supervisor_id" in k.keys()
            and k["owner_supervisor_id"] is not None and k["owner_supervisor_id"] == u["id"])


def is_manager(u):
    return u is not None and u["role"] in MANAGER_ROLES


def is_approver(u):
    return u is not None and u["role"] in APPROVER_ROLES


def has_download(u):
    """Admin always; everyone else only if Admin ticked 'Download' for them."""
    if u is None or is_worker(u):
        return False                     # an Employee login never downloads
    return u["role"] == "admin" or bool(u["can_download"])


def download_scope_cell(u):
    """
    None  -> may export all departments (coordinator / admin)
    id    -> may export only this department (HOD, or employee given download right)
    -1    -> no department set, so nothing can be exported
    """
    if is_manager(u):
        return None
    return u["cell_id"] if u["cell_id"] else -1


def hod_done(k):
    """True when the HOD step of a submitted kaizen is done (now waiting for Admin)."""
    return "hod_approved_at" in k.keys() and bool(k["hod_approved_at"])


def is_final_approver(u):
    return is_manager(u)


def dept_has_hod(cell_id):
    """True when the department has at least one active HOD login."""
    if not cell_id:
        return False
    return query("SELECT 1 FROM users WHERE role = 'hod' AND active = 1 AND cell_id = ? LIMIT 1",
                 (cell_id,), one=True) is not None


def waiting_for_hod(k):
    """The HOD step of this kaizen is still open, and its department has an HOD to do it."""
    return not hod_done(k) and dept_has_hod(k["cell_id"])


def waiting_for_me(u, alias="k"):
    """
    SQL snippet (for 'Submitted' kaizens) selecting the ones this user should act on now:
    HOD -> own department, HOD step not done.  Admin / coordinator -> HOD step done, or no HOD
    in that department (so nothing gets stuck).
    """
    if is_manager(u):
        return f" AND ({alias}.hod_approved_at IS NOT NULL OR NOT {HOD_EXISTS_SQL.format(a=alias)})", ()
    if u["role"] == "hod" and u["cell_id"]:
        return f" AND {alias}.cell_id = ? AND {alias}.hod_approved_at IS NULL", (u["cell_id"],)
    return " AND 1 = 0", ()


def approval_scope(u, alias="k"):
    """SQL snippet limiting kaizens to what this approver may approve."""
    if is_manager(u):
        return "", ()
    if u["role"] == "hod" and u["cell_id"]:
        return f" AND {alias}.cell_id = ?", (u["cell_id"],)
    return " AND 1 = 0", ()


# ---------------------------------------------------------------- per-kaizen checks
def is_own(u, k):
    return k["owner_id"] == u["id"] or k["created_by"] == u["id"]


def same_dept(u, k):
    return bool(u["cell_id"]) and k["cell_id"] == u["cell_id"]


def can_view(u, k):
    if is_worker(u):
        return is_own(u, k)              # an Employee sees only their own kaizens
    if k["status"] == "Approved":
        return True                      # approved kaizens are visible to all
    if k["status"] == "Draft":
        return is_own(u, k)              # drafts are private - even for coordinator/admin
    if is_own(u, k) or is_manager(u) or is_team_kaizen(u, k):
        return True                      # a Supervisor may follow the kaizens of their Employees
    return u["role"] == "hod" and same_dept(u, k)


def can_edit(u, k):
    if k["status"] == "Draft":
        return is_own(u, k)              # nobody else may open or change a draft
    if is_manager(u):
        return True
    if u["role"] == "hod" and same_dept(u, k):
        return True
    if is_own(u, k) and k["status"] == "Submitted":
        return not hod_done(k)           # once the HOD has approved, the owner can no longer change it
    return is_own(u, k) and k["status"] in ("Draft", "Returned")


def can_approve(u, k):
    """
    May this user approve (or return) this kaizen at its current step?
    Called with a full kaizen row, or with a small dict {"cell_id": ...} for department checks
    (e.g. correction requests), where no step check applies.
    """
    keys = k.keys()
    status = k["status"] if "status" in keys else None
    if status == "Draft":
        return False                     # a draft must be submitted first
    if is_manager(u):
        if status in ("Submitted", "Returned"):
            return not waiting_for_hod(k)    # final step only after the HOD (unless the dept has no HOD)
        return True                      # correction requests (no step)
    if not (u["role"] == "hod" and same_dept(u, k)):
        return False
    return not (status == "Submitted" and hod_done(k))   # HOD step already done: Admin's turn


def approve_locked(u, k):
    """Admin looking at a submitted kaizen the HOD has not approved yet: show Approve greyed out."""
    return is_manager(u) and k["status"] == "Submitted" and waiting_for_hod(k)


def can_return(u, k):
    """May this user send the kaizen back for correction? Admin: at any step. HOD: own department,
    while it is still at the HOD step."""
    if k["status"] == "Draft":
        return False
    if is_manager(u):
        return True
    if not (u["role"] == "hod" and same_dept(u, k)):
        return False
    return not (k["status"] == "Submitted" and hod_done(k))


def can_copy(u, k):
    """
    'Copy from existing kaizen' (horizontal deployment on a similar machine / part):
    any APPROVED kaizen - the plant's shared ideas, also for an Employee login, which still cannot
    open other people's kaizen pages - plus every kaizen this person may open. Drafts: own only.
    """
    if k["status"] == "Draft":
        return is_own(u, k)
    return k["status"] == "Approved" or can_view(u, k)


def can_delete(u, k):
    if u["role"] == "admin":
        return True
    return k["status"] == "Draft" and is_own(u, k)


def can_request_correction(u, k):
    return k["status"] == "Approved" and is_own(u, k) and not can_edit(u, k)
