-- =====================================================================
-- AFPL Kaizen Portal - database tables (SQLite)
-- "CREATE TABLE IF NOT EXISTS" means this file is safe to run every time
-- the app starts: existing data is never touched.
-- =====================================================================

-- ---------- Master lists (edited in Settings) ----------
CREATE TABLE IF NOT EXISTS cells (            -- Cell / Department
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pillars (          -- JH, KK, PM, QM, SHE, ET
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS themes (           -- Kaizen themes
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS machines (         -- Part names / machine names (chosen from a list)
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    code        TEXT,                         -- equipment no., e.g. LPDC-03
    cell_id     INTEGER REFERENCES cells(id), -- which department it belongs to (optional)
    active      INTEGER NOT NULL DEFAULT 1,
    sort_order  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_machines_cell ON machines(cell_id);

-- ---------- Users / employees ----------
CREATE TABLE IF NOT EXISTS users (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    emp_code              TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name                  TEXT NOT NULL,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL DEFAULT 'employee'
                          CHECK (role IN ('employee', 'hod', 'coordinator', 'admin', 'worker')),
                          -- 'employee' = Supervisor login, 'worker' = Employee login (given by a Supervisor)
    cell_id               INTEGER REFERENCES cells(id),
    can_download          INTEGER NOT NULL DEFAULT 0,
    active                INTEGER NOT NULL DEFAULT 1,
    must_change_password  INTEGER NOT NULL DEFAULT 1,
    failed_logins         INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    last_login            TEXT,
    signup_status         TEXT,              -- 'Pending' = self sign-up waiting for approval
    lang                  TEXT,              -- screen language chosen at login: 'en' or 'hi'
    supervisor_id         INTEGER REFERENCES users(id),   -- Employee login: the Supervisor who gave it
    session_version       INTEGER NOT NULL DEFAULT 0,     -- +1 when the password changes: other browsers log out
    created_at            TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ---------- Kaizen register ----------
CREATE TABLE IF NOT EXISTS kaizens (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    kaizen_no              TEXT UNIQUE,          -- KZ-2526-0001 (given on first submit)
    no_fy                  TEXT,                 -- FY part of the number, e.g. 2526
    no_seq                 INTEGER,              -- running number part
    legacy_no              TEXT,                 -- number/Sr. No. from the old Excel (imported rows)
    fy                     TEXT,                 -- FY of implementation date, e.g. 2526
    cell_id                INTEGER REFERENCES cells(id),   -- DEPT on the QAS 48 sheet
    machine_id             INTEGER REFERENCES machines(id),-- chosen from the Parts / Machines list
    part_machine           TEXT NOT NULL DEFAULT '',       -- the chosen name, kept as text for exports
    -- ---- heading block of form F/AFPL/QAS/48 ----
    circle_no              TEXT,                 -- CIRCLE NO. \ NAME
    equipment_no           TEXT,                 -- EQP NO.
    equipment_name         TEXT,                 -- EQP NAME
    cell_no                TEXT,                 -- CELL NO.
    cell_name_text         TEXT,                 -- CELL NAME (as typed on the sheet)
    operation              TEXT,                 -- OPERATION
    loss_no                TEXT,                 -- Loss no.
    kaizen_type            TEXT,                 -- Type :
    pqcdsm                 TEXT NOT NULL DEFAULT '',   -- e.g. "P,Q,C"
    pillar_id              INTEGER REFERENCES pillars(id),
    theme_id               INTEGER REFERENCES themes(id),
    theme_other            TEXT,
    idea                   TEXT NOT NULL DEFAULT '',
    before_text            TEXT NOT NULL DEFAULT '',
    before_prod_hr         REAL,
    before_setup_min       REAL,
    before_toolchange_min  REAL,
    before_ppm             REAL,
    before_cost            REAL,
    after_text             TEXT NOT NULL DEFAULT '',
    after_prod_hr          REAL,
    after_setup_min        REAL,
    after_toolchange_min   REAL,
    after_ppm              REAL,
    after_cost             REAL,
    benefit                TEXT NOT NULL DEFAULT '',
    countermeasure         TEXT,                 -- COUNTERMEASURE (what was actually done)
    bench_mark             TEXT,                 -- BENCH MARK
    target_text            TEXT,                 -- TARGET
    results_text           TEXT,                 -- RESULTS
    note                   TEXT,                 -- NOTE
    why1                   TEXT,                 -- WHY WHY ANALYSIS, W1..W5
    why2                   TEXT,
    why3                   TEXT,
    why4                   TEXT,
    why5                   TEXT,
    root_cause             TEXT,                 -- ROOT CAUSE
    sustain_what           TEXT,                 -- KAIZEN SUSTENANCE: WHAT TO DO
    sustain_how            TEXT,                 --                    HOW TO DO
    sustain_frequency      TEXT,                 --                    FREQUENCY
    before_photo           TEXT,
    after_photo            TEXT,
    kaizen_start           TEXT,                 -- KAIZEN START (YYYY-MM-DD)
    kaizen_finish          TEXT,                 -- FINISHED     (YYYY-MM-DD)
    impl_date              TEXT,                 -- YYYY-MM-DD
    month_key              TEXT,                 -- YYYY-MM (auto from impl_date)
    owner_id               INTEGER REFERENCES users(id),   -- implementer (can edit as "own")
    implemented_by         TEXT NOT NULL DEFAULT '',
    team_members           TEXT,
    hd_applicable          INTEGER NOT NULL DEFAULT 0,
    hd_implemented         INTEGER NOT NULL DEFAULT 0,
    mp_worthy              TEXT NOT NULL DEFAULT 'No',
    mp_date                TEXT,
    mp_forwarded           TEXT,
    material_cost          REAL,                 -- MATERIAL COST Rs.
    labour_cost            REAL,                 -- LABOUR  COST Rs.
    cost_incurred          REAL,                 -- TOTAL   COST Rs. (material + labour)
    cost_saved             REAL,
    reg_no                 TEXT,                 -- Reg. No.
    reg_date               TEXT,                 -- Reg. date
    registered_by          TEXT,                 -- Registered By
    row_version            INTEGER NOT NULL DEFAULT 0,   -- +1 on every save (stops two people overwriting each other)
    status                 TEXT NOT NULL DEFAULT 'Draft'
                           CHECK (status IN ('Draft', 'Submitted', 'Returned', 'Approved')),
    remarks                TEXT,
    imported               INTEGER NOT NULL DEFAULT 0,
    copied_from_id         INTEGER,
    created_by             INTEGER REFERENCES users(id),
    created_at             TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_by             INTEGER,
    updated_at             TEXT,
    submitted_at           TEXT,
    approved_by            INTEGER,
    approved_at            TEXT,
    -- Approval chain: 1. HOD (department super) of the kaizen's department, 2. Admin / coordinator.
    -- Status stays 'Submitted' until the final approval; these show the HOD step is done.
    hod_approved_by        INTEGER,
    hod_approved_at        TEXT
);
CREATE INDEX IF NOT EXISTS ix_kz_status   ON kaizens(status);
CREATE INDEX IF NOT EXISTS ix_kz_month    ON kaizens(month_key);
CREATE INDEX IF NOT EXISTS ix_kz_cell     ON kaizens(cell_id);
CREATE INDEX IF NOT EXISTS ix_kz_pillar   ON kaizens(pillar_id);
CREATE INDEX IF NOT EXISTS ix_kz_owner    ON kaizens(owner_id);
CREATE INDEX IF NOT EXISTS ix_kz_creator  ON kaizens(created_by);
CREATE INDEX IF NOT EXISTS ix_kz_nofy     ON kaizens(no_fy, no_seq);
-- Lists stay fast on a big register (measured on 25,000 kaizens: Register 170 ms -> under 1 ms)
CREATE INDEX IF NOT EXISTS ix_kz_status_impl ON kaizens(status, impl_date, id);   -- Register, newest first
CREATE INDEX IF NOT EXISTS ix_kz_impl     ON kaizens(impl_date, id);               -- Register, all statuses
CREATE INDEX IF NOT EXISTS ix_kz_recent   ON kaizens(IFNULL(submitted_at, created_at), id);   -- Home: recent
CREATE INDEX IF NOT EXISTS ix_kz_fy       ON kaizens(fy);                          -- list of years
CREATE INDEX IF NOT EXISTS ix_kz_status_month ON kaizens(status, month_key, cell_id);  -- counts per month / year / dept
CREATE INDEX IF NOT EXISTS ix_kz_latest_approved ON kaizens(status, IFNULL(approved_at, created_at), id);  -- Home: latest approved

-- ---------- Correction requests (for approved kaizens) ----------
CREATE TABLE IF NOT EXISTS correction_requests (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kaizen_id     INTEGER NOT NULL REFERENCES kaizens(id) ON DELETE CASCADE,
    requested_by  INTEGER NOT NULL REFERENCES users(id),
    request_text  TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Done', 'Rejected')),
    handled_by    INTEGER REFERENCES users(id),
    handled_at    TEXT,
    remarks       TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS ix_cr_status ON correction_requests(status);

-- ---------- Horizontal deployment plan (SCOPE & PLAN FOR HORIZONTAL DEPLOYMENT) ----------
CREATE TABLE IF NOT EXISTS hd_plan (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kaizen_id     INTEGER NOT NULL REFERENCES kaizens(id) ON DELETE CASCADE,
    equipment     TEXT NOT NULL DEFAULT '',     -- EQUIPMENT
    target_date   TEXT,                         -- TARGET DATE (free text: "Oct 26")
    responsibility TEXT,                        -- RESPONSIBILITY
    status        TEXT,                         -- STATUS (Planned / In process / Done)
    sort_order    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_hdplan_kaizen ON hd_plan(kaizen_id);

-- ---------- Monthly kaizen targets (Settings) ----------
CREATE TABLE IF NOT EXISTS monthly_targets (
    month_key  TEXT PRIMARY KEY,      -- YYYY-MM
    target     INTEGER NOT NULL DEFAULT 0
);

-- ---------- Simple key/value settings ----------
CREATE TABLE IF NOT EXISTS app_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- ---------- "Forgot password" requests ----------
CREATE TABLE IF NOT EXISTS password_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    emp_code    TEXT NOT NULL,
    note        TEXT,
    status      TEXT NOT NULL DEFAULT 'Pending',
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    handled_by  INTEGER,
    handled_at  TEXT
);

-- ---------- Audit log: who did what, when ----------
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    user_id    INTEGER,
    emp_code   TEXT,
    user_name  TEXT,
    action     TEXT NOT NULL,        -- create / edit / approve / return / delete / download / ...
    entity     TEXT,                 -- kaizen / user / cells / report / ...
    entity_id  TEXT,
    details    TEXT,                 -- JSON: {"field": ["old", "new"], ...}
    ip         TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log(entity, entity_id);
