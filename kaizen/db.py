"""
db.py - Database connection helpers (plain sqlite3, no ORM, easy to read).

Use inside the web app:
    from .db import query, execute
    rows = query("SELECT * FROM cells WHERE active = ?", (1,))
    row  = query("SELECT * FROM users WHERE id = ?", (5,), one=True)
    new_id = execute("INSERT INTO cells(name) VALUES (?)", ("Fettling",))
"""
import os
import sqlite3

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


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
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


def _upgrade(conn):
    """Add columns introduced after the first install (keeps existing data)."""
    user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "signup_status" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN signup_status TEXT")
    if "lang" not in user_cols:
        # Screen language chosen by the user at login: 'en' or 'hi'.
        conn.execute("ALTER TABLE users ADD COLUMN lang TEXT")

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

    # names already used on existing kaizens (including imported Excel rows)
    for row in conn.execute("SELECT DISTINCT TRIM(part_machine) AS n, cell_id FROM kaizens "
                            "WHERE TRIM(IFNULL(part_machine, '')) <> ''"):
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
