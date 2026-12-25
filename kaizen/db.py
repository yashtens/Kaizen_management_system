"""
db.py - Database connection helpers (plain sqlite3, no ORM, easy to read).

Use inside the web app:
    from .db import query, execute
    rows = query("SELECT * FROM cells WHERE active = ?", (1,))
    row  = query("SELECT * FROM users WHERE id = ?", (5,), one=True)
    new_id = execute("INSERT INTO cells(name) VALUES (?)", ("Fettling",))
"""
import os
import re
import sqlite3
import time
from datetime import datetime

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA_FILE = os.path.join(os.path.dirname(__file__), "schema.sql")

# Starting values for the master lists. All are editable later in Settings.
# Activity pillars as printed on form F/AFPL/QAS/48
DEFAULT_PILLARS = ["KK", "JH", "QM", "PM", "SHE", "OT", "DM", "E&T", "PPC"]
DEFAULT_THEMES = [
    "Productivity improvement", "Quality improvement", "Cost saving", "Safety",
    "5S", "Set-up time reduction", "Energy saving", "Other",
]
# Starter departments - rename / add / deactivate in Settings > Cells.
DEFAULT_CELLS = [
    "HPDC", "LPDC", "GDC", "Core Shop", "Fettling", "Machining", "Powder Coating",
    "Tool Room", "Quality", "Maintenance", "Stores", "Assembly", "Foundry",
]
# Starter Parts / Machines list - the kaizen form only lets people CHOOSE from this list,
# so Admin / Kaizen coordinator keeps it up to date in Settings > Parts / Machines.
DEFAULT_MACHINES = [
    ("HPDC-1", "HPDC"), ("HPDC-2", "HPDC"), ("HPDC-3", "HPDC"), ("HPDC-4", "HPDC"),
    ("LPDC-1", "LPDC"), ("LPDC-2", "LPDC"), ("LPDC-3", "LPDC"), ("LPDC-4", "LPDC"),
    ("LPDC-5", "LPDC"), ("LPDC-6", "LPDC"), ("LPDC-7", "LPDC"), ("LPDC-8", "LPDC"),
    ("GDC-1", "GDC"), ("GDC-2", "GDC"), ("GDC-3", "GDC"),
    ("Melting Furnace-1", "Foundry"), ("Melting Furnace-2", "Foundry"),
    ("Holding Furnace", "Foundry"), ("Ageing Furnace", "Foundry"),
    ("Core Shooter-1", "Core Shop"), ("Core Shooter-2", "Core Shop"),
    ("Trimming Press", "Fettling"), ("Shot Blasting Machine", "Fettling"),
    ("Linishing Machine", "Fettling"), ("Vibratory Deburring", "Fettling"),
    ("CNC-1", "Machining"), ("CNC-2", "Machining"), ("VMC-1", "Machining"),
    ("SPM Leak Testing", "Machining"),
    ("Powder Coating Line", "Powder Coating"),
    ("Die Preheater", "Tool Room"), ("EDM Machine", "Tool Room"),
    ("CMM", "Quality"), ("Spectrometer", "Quality"), ("X-Ray Machine", "Quality"),
    ("Air Compressor", "Maintenance"), ("LT Panel-1", "Maintenance"),
    ("LT Panel-2", "Maintenance"), ("DG Set", "Maintenance"),
    ("Cooling Tower", "Maintenance"), ("Chiller Unit", "Maintenance"),
    ("Overhead Crane", "Maintenance"), ("Forklift", "Stores"),
    ("Assembly Line-1", "Assembly"), ("Assembly Line-2", "Assembly"),
    ("General / Plant-wide", None),
]
DEFAULT_ADMIN_CODE = "admin"
DEFAULT_ADMIN_PASSWORD = "admin@123"   # must be changed at first login


def connect(path):
    """Open a connection that returns rows usable like dicts: row["name"]."""
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    """One connection per web request, closed automatically afterwards."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


# The query planner needs table statistics (sqlite_stat1) to pick the right index; without them it
# may, e.g., count one person's kaizens by walking through every Approved kaizen. They are made at
# start-up and refreshed at most once an hour: "PRAGMA optimize" re-checks only the tables that
# changed a lot since, so it is normally a no-op of well under a millisecond.
OPTIMIZE_EVERY = 3600
_last_optimize = [time.monotonic()]


def optimize(conn, full=False):
    try:
        conn.execute("PRAGMA analysis_limit = 1000")      # sample, so it stays fast on a big register
        conn.execute("PRAGMA optimize = 0x10002" if full else "PRAGMA optimize")
    except sqlite3.Error:
        pass                                               # only a speed-up: never fail a page for it


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        if time.monotonic() - _last_optimize[0] > OPTIMIZE_EVERY:
            _last_optimize[0] = time.monotonic()
            optimize(conn)
        conn.close()


def query(sql, args=(), one=False):
    """Run a SELECT. one=True returns a single row (or None)."""
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=(), commit=True):
    """Run INSERT/UPDATE/DELETE. Returns the new row id for INSERTs."""
    conn = get_db()
    cur = conn.execute(sql, args)
    if commit:
        conn.commit()
    return cur.lastrowid


def init_schema(conn):
    """Create tables (if missing) and fill the starting master data once."""
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        conn.executescript(f.read())
    # WAL mode lets many people read while one person saves.
    conn.execute("PRAGMA journal_mode = WAL")
    _upgrade(conn)
    _seed_defaults(conn)
    conn.commit()
    optimize(conn, full=True)


# Columns added to `kaizens` after the first install, in the order they appeared.
# "name TYPE" - exactly as it is written in schema.sql.
KAIZEN_NEW_COLUMNS = [
    ("machine_id", "INTEGER REFERENCES machines(id)"),
    # heading block of form F/AFPL/QAS/48
    ("circle_no", "TEXT"), ("equipment_no", "TEXT"), ("equipment_name", "TEXT"),
    ("cell_no", "TEXT"), ("cell_name_text", "TEXT"), ("operation", "TEXT"),
    ("loss_no", "TEXT"), ("kaizen_type", "TEXT"),
    # body of the sheet
    ("countermeasure", "TEXT"), ("bench_mark", "TEXT"), ("target_text", "TEXT"),
    ("results_text", "TEXT"), ("note", "TEXT"),
    ("why1", "TEXT"), ("why2", "TEXT"), ("why3", "TEXT"), ("why4", "TEXT"), ("why5", "TEXT"),
    ("root_cause", "TEXT"),
    ("sustain_what", "TEXT"), ("sustain_how", "TEXT"), ("sustain_frequency", "TEXT"),
    ("kaizen_start", "TEXT"), ("kaizen_finish", "TEXT"),
    ("material_cost", "REAL"), ("labour_cost", "REAL"),
    ("reg_no", "TEXT"), ("reg_date", "TEXT"), ("registered_by", "TEXT"),
    # +1 on every save: a save only goes through if nobody else saved in between
    ("row_version", "INTEGER NOT NULL DEFAULT 0"),
    # approval chain: HOD step done (then Admin / coordinator gives the final approval)
    ("hod_approved_by", "INTEGER"), ("hod_approved_at", "TEXT"),
]


# The role list inside the users table:  CHECK (role IN ('employee', 'hod', ...))
_ROLE_CHECK_RE = re.compile(r"(CHECK\s*\(\s*role\s+IN\s*\()([^)]*)\)", re.IGNORECASE)


def _users_sql(conn):
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone()
    return row[0] if row else ""


def _backup_before_upgrade(conn, tag):
    """
    Copy the whole database before a change to a table's layout, next to the database in
    a 'before-upgrade' folder, so IT can go back if anything looks wrong afterwards.
    Returns the backup path (None for a database that is not a file).
    """
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row[2] if row else ""
    if not path:
        return None
    folder = os.path.join(os.path.dirname(path), "before-upgrade")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, f"{os.path.splitext(os.path.basename(path))[0]}-"
                                  f"{datetime.now():%Y%m%d-%H%M%S}-{tag}.db")
    conn.commit()
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    return target


def _allow_worker_role(conn):
    """
    Employee logins (role 'worker', added 2026-12-23) need the new role name in the users table's
    role list. SQLite cannot change that list in place, so the table is copied to a new one with the
    longer list (the safe way described in the SQLite manual): same columns, same ids, same rows.
    A full copy of the database is saved first. Runs only once.
    """
    sql = _users_sql(conn)
    m = _ROLE_CHECK_RE.search(sql)
    if not m or "'worker'" in m.group(2):
        return False
    new_sql = _ROLE_CHECK_RE.sub(lambda x: x.group(1) + x.group(2).rstrip() + ", 'worker')", sql, count=1)
    new_sql, n = re.subn(r'^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?["`\[]?users["`\]]?',
                         "CREATE TABLE users_rebuild", new_sql, count=1, flags=re.IGNORECASE)
    if n != 1:
        raise RuntimeError("Unexpected layout of the users table - upgrade stopped, nothing changed.")

    _backup_before_upgrade(conn, "employee-logins")
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")           # only possible outside a transaction
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            problems_before = len(conn.execute("PRAGMA foreign_key_check").fetchall())
            seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'users'").fetchone()
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            conn.execute("DROP TABLE IF EXISTS users_rebuild")
            conn.execute(new_sql)
            conn.execute("INSERT INTO users_rebuild SELECT * FROM users")
            conn.execute("DROP TABLE users")
            conn.execute("ALTER TABLE users_rebuild RENAME TO users")
            if seq:          # new logins keep getting new ids (never the id of a deleted login)
                conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'users'", (seq[0],))
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] != count:
                raise RuntimeError("users table copy is incomplete")
            if len(conn.execute("PRAGMA foreign_key_check").fetchall()) > problems_before:
                raise RuntimeError("users table copy broke links to kaizens")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return True


def _upgrade(conn):
    """Add columns introduced after the first install (keeps existing data)."""
    _allow_worker_role(conn)
    user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "signup_status" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN signup_status TEXT")
    if "lang" not in user_cols:
        # Screen language chosen by the user at login: 'en' or 'hi'.
        conn.execute("ALTER TABLE users ADD COLUMN lang TEXT")
    if "supervisor_id" not in user_cols:
        # Employee login: the Supervisor who gave it (and who looks after it)
        conn.execute("ALTER TABLE users ADD COLUMN supervisor_id INTEGER REFERENCES users(id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_users_supervisor ON users(supervisor_id)")
    if "session_version" not in user_cols:
        # +1 when the password is changed or reset: every browser still logged in with the old one logs out
        conn.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")

    # One waiting correction request per kaizen (two quick clicks used to make two). Any older doubles
    # are closed first, otherwise the rule could not be added.
    conn.execute("UPDATE correction_requests SET status = 'Rejected', remarks = 'Same request twice - closed "
                 "automatically', handled_at = datetime('now', 'localtime') WHERE status = 'Pending' AND EXISTS "
                 "(SELECT 1 FROM correction_requests o WHERE o.kaizen_id = correction_requests.kaizen_id "
                 "AND o.status = 'Pending' AND o.id < correction_requests.id)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cr_one_pending ON correction_requests(kaizen_id) "
                 "WHERE status = 'Pending'")

    kz_cols = {r[1] for r in conn.execute("PRAGMA table_info(kaizens)")}
    for name, coltype in KAIZEN_NEW_COLUMNS:
        if name not in kz_cols:
            conn.execute(f"ALTER TABLE kaizens ADD COLUMN {name} {coltype}")


def _seed_list(conn, table, names):
    if conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0:
        conn.executemany(
            f"INSERT INTO {table}(name, sort_order) VALUES (?, ?)",
            [(n, i) for i, n in enumerate(names, start=1)],
        )


def _seed_machines(conn):
    """
    Fill the Parts / Machines list the first time.
    Any part name already typed on an old kaizen is added too, so nothing is lost
    when the form changes from a text box to a drop-down.
    """
    cells = {r[1].lower(): r[0] for r in conn.execute("SELECT id, name FROM cells")}
    have = {r[0].lower() for r in conn.execute("SELECT name FROM machines")}
    order = conn.execute("SELECT IFNULL(MAX(sort_order), 0) FROM machines").fetchone()[0]

    if not have:
        for name, cell in DEFAULT_MACHINES:
            order += 1
            conn.execute("INSERT INTO machines(name, cell_id, sort_order) VALUES (?, ?, ?)",
                         (name, cells.get((cell or "").lower()), order))
            have.add(name.lower())

    # names already used on approved kaizens (including imported Excel rows). Not yet approved ones are
    # left out: a name from a Supervisor's import joins the list only once HOD and Admin have approved it.
    for row in conn.execute("SELECT DISTINCT TRIM(part_machine) AS n, cell_id FROM kaizens "
                            "WHERE TRIM(IFNULL(part_machine, '')) <> '' AND status = 'Approved'"):
        if row[0].lower() not in have:
            order += 1
            conn.execute("INSERT INTO machines(name, cell_id, sort_order) VALUES (?, ?, ?)",
                         (row[0], row[1], order))
            have.add(row[0].lower())

    # link old kaizens to the list entry with the same name
    conn.execute("UPDATE kaizens SET machine_id = (SELECT m.id FROM machines m "
                 "WHERE m.name = kaizens.part_machine COLLATE NOCASE) "
                 "WHERE machine_id IS NULL AND TRIM(IFNULL(part_machine, '')) <> ''")


def _seed_defaults(conn):
    _seed_list(conn, "pillars", DEFAULT_PILLARS)
    _seed_list(conn, "themes", DEFAULT_THEMES)
    _seed_list(conn, "cells", DEFAULT_CELLS)
    _seed_machines(conn)
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        conn.execute(
            "INSERT INTO users(emp_code, name, password_hash, role, can_download, must_change_password) "
            "VALUES (?, ?, ?, 'admin', 1, 1)",
            (DEFAULT_ADMIN_CODE, "Administrator", generate_password_hash(DEFAULT_ADMIN_PASSWORD)),
        )


def get_setting(key, default=None):
    row = query("SELECT value FROM app_settings WHERE key = ?", (key,), one=True)
    return row["value"] if row and row["value"] not in (None, "") else default


def set_setting(key, value):
    execute(
        "INSERT INTO app_settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def init_app(app):
    """Called once by create_app(): register cleanup and make sure tables exist."""
    app.teardown_appcontext(close_db)
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    conn = connect(app.config["DATABASE"])
    try:
        init_schema(conn)
    finally:
        conn.close()
