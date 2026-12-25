r"""
perf_check.py - How fast is every page when the portal holds YEARS of data?

Builds a throw-away database in a temporary folder (the real database is never touched):
  25 departments, 80 parts/machines, 1 Admin, 25 HODs, 50 Supervisors, 400 Employee logins,
  25,000 kaizens over 7 financial years (statuses like real life), HD plans, 250,000 audit lines,
then opens every heavy page as each login type and prints the time the server needed.

Run (from the project folder):
    venv\Scripts\python scripts\perf_check.py              (about 2 minutes)
    venv\Scripts\python scripts\perf_check.py --kaizens 50000 --keep

  --kaizens N   number of kaizens to create (default 25000)
  --repeat N    times each page is opened (default 5; the middle value is shown)
  --keep        keep the test database and print where it is
Pages slower than 300 ms are marked SLOW, slower than 1 s VERY SLOW.
"""
import argparse
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from werkzeug.security import generate_password_hash  # noqa: E402

from kaizen import create_app  # noqa: E402
from kaizen.db import connect  # noqa: E402

FY_FIRST = 2020           # FY 2020-21 ... 2026-27
FY_COUNT = 7
WORDS = ("loading fixture poka-yoke guide pin die casting core shooter trimming leak test spray nozzle cycle "
         "time reduced porosity cold shut shrinkage ejector pin coolant flow fettling burr gauge layout 5S "
         "kanban tray handling fatigue reduced safety guard interlock energy saving compressed air leak").split()


def sentence(rng, n=18):
    return " ".join(rng.choice(WORDS) for _ in range(n)).capitalize() + "."


def build(db_path, n_kaizens, seed=7):
    rng = random.Random(seed)
    conn = connect(db_path)
    pw = generate_password_hash("pass123", method="pbkdf2:sha256:1000")      # fast hash: test data only
    for i in range(12):
        conn.execute("INSERT OR IGNORE INTO cells(name, sort_order) VALUES (?, ?)", (f"Cell {i + 1:02d}", 100 + i))
    cells = [r[0] for r in conn.execute("SELECT id FROM cells")]
    for i in range(80):
        conn.execute("INSERT OR IGNORE INTO machines(name, code, cell_id) VALUES (?, ?, ?)",
                     (f"Machine {i + 1:03d}", f"EQ-{i + 1:03d}", rng.choice(cells)))
    machines = [(r[0], r[1]) for r in conn.execute("SELECT id, name FROM machines")]
    pillars = [r[0] for r in conn.execute("SELECT id FROM pillars")]
    themes = [r[0] for r in conn.execute("SELECT id FROM themes")]

    conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE emp_code = 'admin'", (pw,))
    hods, sups, workers = {}, {}, {}
    for n, cell in enumerate(cells):
        hods[cell] = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                                  "must_change_password) VALUES (?, ?, ?, 'hod', ?, 1, 0)",
                                  (f"H{n:03d}", f"Hod {n}", pw, cell)).lastrowid
        sups[cell] = []
        for s in range(2):
            sid = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                               "must_change_password) VALUES (?, ?, ?, 'employee', ?, 1, 0)",
                               (f"S{n:03d}{s}", f"Supervisor {n}-{s}", pw, cell)).lastrowid
            sups[cell].append(sid)
            workers[sid] = [conn.execute(
                "INSERT INTO users(emp_code, name, password_hash, role, cell_id, supervisor_id, must_change_password) "
                "VALUES (?, ?, ?, 'worker', ?, ?, 0)", (f"W{n:03d}{s}{w}", f"Worker {n}-{s}-{w}", pw, cell, sid)).lastrowid
                for w in range(8)]

    start = date(FY_FIRST, 4, 1)
    days = (date(FY_FIRST + FY_COUNT, 3, 31) - start).days
    today = date.today()
    rows, seq = [], {}
    for i in range(n_kaizens):
        d = min(start + timedelta(days=int(days * (i / n_kaizens)) + rng.randint(0, 3)), today)
        fy = f"{d.year % 100:02d}{(d.year + 1) % 100:02d}" if d.month >= 4 else f"{(d.year - 1) % 100:02d}{d.year % 100:02d}"
        cell = rng.choice(cells)
        sup = rng.choice(sups[cell])
        owner = rng.choice(workers[sup] + [sup])
        r = rng.random()
        status = "Approved" if r < 0.92 or d < today - timedelta(days=60) else (
            "Submitted" if r < 0.96 else "Returned" if r < 0.98 else "Draft")
        number = None
        if status != "Draft":
            seq[fy] = seq.get(fy, 0) + 1
            number = f"KZ-{fy}-{seq[fy]:04d}"
        mid, mname = rng.choice(machines)
        hd_app = rng.choice((0, 0, 0, 1, 2, 3))
        hod_done = status == "Approved" or (status == "Submitted" and rng.random() < 0.5)
        ts = d.isoformat() + " 10:00:00"
        rows.append((number, fy if number else None, seq.get(fy) if number else None, fy, cell, mid, mname,
                     ",".join(sorted(rng.sample("PQCDSM", rng.randint(1, 3)), key="PQCDSM".index)),
                     rng.choice(pillars), rng.choice(themes), sentence(rng), sentence(rng, 25), sentence(rng, 25),
                     sentence(rng, 10), d.isoformat(), d.strftime("%Y-%m"), owner, f"Worker {owner}", hd_app,
                     rng.randint(0, hd_app), round(rng.uniform(0, 250000), 2), round(rng.uniform(0, 20000), 2),
                     status, owner, ts, ts, ts if status != "Draft" else None,
                     hods[cell] if hod_done else None, ts if hod_done else None,
                     1 if status == "Approved" else None, ts if status == "Approved" else None))
    conn.executemany(
        "INSERT INTO kaizens(kaizen_no, no_fy, no_seq, fy, cell_id, machine_id, part_machine, pqcdsm, pillar_id, "
        "theme_id, idea, before_text, after_text, benefit, impl_date, month_key, owner_id, implemented_by, "
        "hd_applicable, hd_implemented, cost_saved, cost_incurred, status, created_by, created_at, updated_at, "
        "submitted_at, hod_approved_by, hod_approved_at, approved_by, approved_at) "
        "VALUES (" + ",".join("?" * 31) + ")", rows)
    ids = [r[0] for r in conn.execute("SELECT id FROM kaizens WHERE status = 'Approved'")]
    conn.executemany("INSERT INTO hd_plan(kaizen_id, equipment, target_date, responsibility, status) "
                     "VALUES (?, 'Line 2', 'Mar 27', 'Maintenance', 'Planned')",
                     [(k,) for k in rng.sample(ids, len(ids) // 7)])
    conn.executemany("INSERT INTO correction_requests(kaizen_id, requested_by, request_text, status) "
                     "VALUES (?, 1, 'Please correct the cost', ?)",
                     [(k, "Pending" if j < 50 else "Done") for j, k in enumerate(rng.sample(ids, 300))])
    for fy in range(FY_FIRST, FY_FIRST + FY_COUNT):
        for m in range(12):
            y, mo = (fy, m + 4) if m < 9 else (fy + 1, m - 8)
            conn.execute("INSERT OR REPLACE INTO monthly_targets(month_key, target) VALUES (?, ?)",
                         (f"{y}-{mo:02d}", 300))
    users = [r[0] for r in conn.execute("SELECT id FROM users")]
    conn.executemany("INSERT INTO audit_log(ts, user_id, emp_code, user_name, action, entity, entity_id, details, ip) "
                     "VALUES (?, ?, 'X', 'Someone', ?, 'kaizen', ?, '{\"status\": [\"Submitted\", \"Approved\"]}', "
                     "'10.0.0.5')",
                     [(f"{start + timedelta(days=i * days // 250000)} 10:00:00", rng.choice(users),
                       rng.choice(("login", "edit", "approve", "create")), str(rng.choice(ids)))
                      for i in range(250000)])
    conn.commit()
    conn.execute("ANALYZE")
    conn.close()
    pick_sup = sups[cells[0]][0]
    return {"hod": f"H{cells.index(cells[0]):03d}", "sup": "S0000", "worker": "W00000", "sup_id": pick_sup}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kaizens", type=int, default=25000)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="kaizen_perf_")
    db = os.path.join(tmp, "perf.db")
    try:
        t0 = time.perf_counter()
        app = create_app({"TESTING": True, "CSRF_DISABLED": True, "SECRET_KEY": "perf", "DATABASE": db,
                          "UPLOAD_FOLDER": os.path.join(tmp, "up")})
        who = build(db, args.kaizens)
        conn = connect(db)
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("kaizens", "users", "audit_log", "hd_plan")}
        sample = conn.execute("SELECT id FROM kaizens WHERE status = 'Approved' ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.close()
        print(f"Test database built in {time.perf_counter() - t0:.0f} s: {counts}  ({os.path.getsize(db) // 1048576} MB)")

        def client(code):
            c = app.test_client()
            r = c.post("/login", data={"emp_code": code, "password": "pass123"})
            assert r.status_code == 302, code
            return c

        pages = [
            ("admin", ["/", "/register", "/register?status=all", "/register?sort=cost_saved&dir=desc",
                       "/register?page=900", "/register?q=porosity", "/dashboard", "/dashboard/data",
                       "/dashboard/data?fy=all", "/dashboard/version", "/approvals/", "/approvals/?tab=hod",
                       "/approvals/?tab=corrections", "/audit", "/audit?q=approve", "/audit?page=4000",
                       "/settings/users", "/reports/", "/reports/register.xlsx", "/reports/summary.xlsx",
                       f"/kaizen/{sample}", "/kaizen/new", "/api/kaizen-search?q=poka", "/api/parts?q=Mach",
                       "/kaizen/new?copy=34"]),
            (who["hod"], ["/", "/approvals/", "/register?status=all", "/dashboard", "/dashboard/data",
                          "/reports/register.xlsx", "/my"]),
            (who["sup"], ["/", "/team/", "/register", "/dashboard/data", "/my", "/import/"]),
            (who["worker"], ["/", "/my", "/kaizen/new", "/api/kaizen-search?for=copy&q=poka"]),
        ]
        print(f"\n{'login':8s} {'page':48s} {'median':>8s} {'max':>8s} {'size':>8s}")
        slow = []
        for code, urls in pages:
            c = client(code)
            for url in urls:
                times, size, status = [], 0, None
                for _ in range(args.repeat):
                    t = time.perf_counter()
                    r = c.get(url)
                    times.append((time.perf_counter() - t) * 1000)
                    size, status = len(r.data), r.status_code
                med = statistics.median(times)
                mark = "VERY SLOW" if med > 1000 else "SLOW" if med > 300 else ""
                if status != 200:
                    mark += f" status {status}"
                if mark:
                    slow.append((code, url, med))
                print(f"{code:8s} {url:48s} {med:7.0f}ms {max(times):7.0f}ms {size / 1024:7.0f}K {mark}")
        print("\nSlow pages:", "none" if not slow else "")
        for code, url, med in slow:
            print(f"  {code} {url}: {med:.0f} ms")
    finally:
        if args.keep:
            print("\nTest database kept:", db)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
