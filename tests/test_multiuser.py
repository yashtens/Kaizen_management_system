# -*- coding: utf-8 -*-
"""
Many people at the same time - against the REAL production server (Waitress, 8 threads),
exactly as on the plant LAN: real HTTP, real logins, CSRF tokens, cookies per person.

  1. 30 people (HOD logins) log in together and each submits 4 kaizens at the same moment,
     while also opening the Register and Dashboard.
  2. 2 HODs and the coordinator approve the SAME kaizens at the same moment (the coordinator
     must never get ahead of the HOD), then the coordinator and Admin race for the final
     approval of the rest (each kaizen must be approved once only).
  3. The admin checks an Excel import while employees keep submitting.

Checked: no server error, nothing lost, kaizen numbers unique and without gaps,
nobody sees another person's session, database file healthy.
Run:  venv\\Scripts\\python -m unittest tests.test_multiuser -v   (about 30-60 s)
"""
import http.cookiejar
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from waitress.server import create_server  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

from kaizen import create_app  # noqa: E402
from kaizen.db import connect  # noqa: E402

EMPLOYEES = int(os.environ.get("LOAD_USERS", "30"))      # set LOAD_USERS=80 for a bigger run
KAIZENS_EACH = 4
TODAY = date.today().isoformat()
CSRF_RE = re.compile(r'<meta name="csrf-token" content="([0-9a-f]+)"')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    """One person with their own cookies, like one PC or phone."""

    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)
        self.csrf = None
        self.times = []

    def _open(self, req):
        t = time.perf_counter()
        try:
            with self.opener.open(req, timeout=60) as r:
                status, body, loc = r.status, r.read().decode("utf-8", "replace"), r.headers.get("Location")
        except urllib.error.HTTPError as e:
            status, body, loc = e.code, e.read().decode("utf-8", "replace"), e.headers.get("Location")
        self.times.append(time.perf_counter() - t)
        m = CSRF_RE.search(body)
        if m:
            self.csrf = m.group(1)
        return status, body, loc

    def get(self, path):
        return self._open(urllib.request.Request(self.base + path))

    def post(self, path, data, files=None):
        if self.csrf is None:
            self.get("/login")
        data = dict(data, csrf_token=self.csrf)
        if files:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in data.items():
                for item in (v if isinstance(v, list) else [v]):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{item}\r\n'.encode())
            for k, (name, content) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
            body = b"".join(parts) + f"--{boundary}--\r\n".encode()
            ctype = f"multipart/form-data; boundary={boundary}"
        else:
            body = urllib.parse.urlencode(data, doseq=True).encode()
            ctype = "application/x-www-form-urlencoded"
        return self._open(urllib.request.Request(self.base + path, data=body, headers={"Content-Type": ctype}))

    def login(self, code):
        self.get("/login")
        status, _b, loc = self.post("/login", {"emp_code": code, "password": "pass123"})
        assert status == 302 and "/login" not in (loc or ""), f"login failed for {code}: {status} {loc}"
        self.get("/")                       # like a browser: open the home page (new session -> new form token)


class MultiUserTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.dbfile = os.path.join(cls.tmp, "live.db")
        cls.app = create_app({"SECRET_KEY": "load-test", "DATABASE": cls.dbfile,
                              "UPLOAD_FOLDER": os.path.join(cls.tmp, "up")})
        conn = connect(cls.dbfile)
        pw = generate_password_hash("pass123")
        cells = [r[0] for r in conn.execute("SELECT id FROM cells ORDER BY id LIMIT 2")]
        cls.cells = cells
        cls.machine = {}
        for c in cells:
            cls.machine[c] = conn.execute("INSERT INTO machines(name, cell_id) VALUES (?, ?)",
                                          (f"Load test machine {c}", c)).lastrowid
        # Only HOD and Admin can log in: the 30 people entering kaizens are HODs of a third department
        # ("Load Bay"), so the kaizens they enter for the two test departments still need LH1 / LH2 first.
        load_bay = conn.execute("INSERT INTO cells(name) VALUES ('Load Bay')").lastrowid
        users = [(f"L{i:03d}", f"Load Employee {i:03d}", "hod", load_bay) for i in range(EMPLOYEES)]
        users += [("LH1", "Load Hod One", "hod", cells[0]), ("LH2", "Load Hod Two", "hod", cells[1]),
                  ("LC1", "Load Coordinator", "coordinator", None)]
        for code, name, role, cell in users:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, must_change_password) "
                         "VALUES (?, ?, ?, ?, ?, 0)", (code, name, pw, role, cell))
        conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE emp_code = 'admin'", (pw,))
        conn.commit()
        conn.close()
        # The same server as run.py uses for normal work (8 threads)
        cls.server = create_server(cls.app, host="127.0.0.1", port=0, threads=8)
        cls.base = f"http://127.0.0.1:{cls.server.effective_port}"
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.thread.join(timeout=10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def db(self):
        c = sqlite3.connect(self.dbfile, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def report(self, title, browsers, started):
        times = sorted(t for b in browsers for t in b.times)
        p95 = times[int(len(times) * 0.95) - 1] if times else 0
        print(f"\n  {title}: {len(times)} requests by {len(browsers)} people in {time.perf_counter() - started:.1f} s"
              f" - slowest {times[-1]:.2f} s, 95% under {p95:.2f} s", end="")

    # ------------------------------------------------------------------ the scenario
    def test_many_people_at_once(self):
        errors = []

        def check(what, status, ok=(200, 302)):
            if status not in ok:
                errors.append(f"{what}: HTTP {status}")

        # ---- 1. 30 employees log in and submit at the same moment
        employees = [Browser(self.base) for _ in range(EMPLOYEES)]
        barrier = threading.Barrier(EMPLOYEES)

        def employee_work(i):
            b, code = employees[i], f"L{i:03d}"
            b.login(code)
            barrier.wait()                                       # everybody starts together
            cell = self.cells[i % 2]
            for n in range(KAIZENS_EACH):
                s, _body, loc = b.post("/kaizen/new", {
                    "cell_id": cell, "machine_id": self.machine[cell], "idea": f"{code} idea {n}",
                    "impl_date": TODAY, "implemented_by": "Shop Worker", "pqcdsm": "Q", "action": "submit"})
                check(f"{code} submit {n}", s, (302,))
                if loc and "/login" in loc:
                    errors.append(f"{code} was logged out while submitting")
                for page in ("/register", "/dashboard/data", "/my"):
                    s, body, _l = b.get(page)
                    check(f"{code} {page}", s)
            s, body, _l = b.get("/my")
            # Each person must see their own name and their own kaizens only - never someone else's
            if f"Load Employee {i:03d}" not in body:
                errors.append(f"{code} does not see own name on My Kaizens")
            other = f"L{(i + 1) % EMPLOYEES:03d} idea"
            if other in body:
                errors.append(f"{code} sees another person's kaizens on My Kaizens")

        started = time.perf_counter()
        with ThreadPoolExecutor(EMPLOYEES) as pool:
            for f in [pool.submit(employee_work, i) for i in range(EMPLOYEES)]:
                f.result()
        self.report("Submit", employees, started)
        self.assertEqual(errors, [])

        total = EMPLOYEES * KAIZENS_EACH
        c = self.db()
        rows = c.execute("SELECT kaizen_no, no_seq, status FROM kaizens").fetchall()
        self.assertEqual(len(rows), total, "kaizens lost or doubled")
        self.assertTrue(all(r["status"] == "Submitted" for r in rows))
        nos = [r["kaizen_no"] for r in rows]
        self.assertEqual(len(set(nos)), total, "two kaizens got the same number")
        self.assertEqual(sorted(r["no_seq"] for r in rows), list(range(1, total + 1)), "gap in kaizen numbers")
        ids = [r[0] for r in c.execute("SELECT id FROM kaizens")]
        c.close()

        # ---- 2. three approvers approve the SAME kaizens at the same moment
        approvers = {code: Browser(self.base) for code in ("LH1", "LH2", "LC1")}
        for code, b in approvers.items():
            b.login(code)
        start = threading.Barrier(len(approvers))

        def approve_all(code):
            b = approvers[code]
            for kid in ids:                                       # same kaizen, same instant, for all three
                start.wait()
                s, _body, _l = b.post(f"/approvals/{kid}/approve", {"remarks": f"ok by {code}"})
                check(f"{code} approve {kid}", s, (302, 403))      # 403 = already approved by someone else

        started = time.perf_counter()
        with ThreadPoolExecutor(len(approvers)) as pool:
            for f in [pool.submit(approve_all, code) for code in approvers]:
                f.result()
        self.report("Approve", list(approvers.values()), started)
        self.assertEqual(errors, [])
        c = self.db()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens WHERE hod_approved_at IS NULL").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens WHERE status = 'Approved' AND hod_approved_at IS NULL")
                         .fetchone()[0], 0, "Admin approved a kaizen before its HOD")
        rest = [r[0] for r in c.execute("SELECT id FROM kaizens WHERE status = 'Submitted'")]
        c.close()

        # ---- 2b. coordinator and Admin race for the final approval of the rest
        finals = {"LC1": approvers["LC1"], "admin": Browser(self.base)}
        finals["admin"].login("admin")
        race = threading.Barrier(len(finals))

        def final_all(code):
            for kid in rest:
                race.wait()
                s, _body, _l = finals[code].post(f"/approvals/{kid}/approve", {"remarks": f"final by {code}"})
                check(f"{code} final {kid}", s, (302, 403))

        started = time.perf_counter()
        with ThreadPoolExecutor(len(finals)) as pool:
            for f in [pool.submit(final_all, code) for code in finals]:
                f.result()
        self.report("Final approve", list(finals.values()), started)
        self.assertEqual(errors, [])
        c = self.db()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens WHERE status = 'Approved'").fetchone()[0], total)
        twice = c.execute("SELECT entity_id, COUNT(*) FROM audit_log WHERE action = 'approve' "
                          "GROUP BY entity_id HAVING COUNT(*) > 1").fetchall()
        self.assertEqual(twice, [], "a kaizen was approved twice by two people at the same moment")
        c.close()

        # ---- 3. admin checks an Excel import while employees keep submitting
        from test_import_page import register_xlsx
        admin = Browser(self.base)
        admin.login("admin")
        more = [Browser(self.base) for _ in range(10)]
        for i, b in enumerate(more):
            b.login(f"L{i:03d}")
        go = threading.Barrier(len(more) + 1)

        def admin_import():
            go.wait()
            for _ in range(3):
                s, body, _l = admin.post("/import/check", {"mode": "add"},
                                         files={"file": ("register.xlsx", register_xlsx().getvalue())})
                check("admin import check", s, (200,))
                if "Import 2 kaizens now" not in body:
                    errors.append("import check page not as expected")

        def late_submit(i):
            go.wait()
            cell = self.cells[i % 2]
            for n in range(3):
                s, _b, _l = more[i].post("/kaizen/new", {"cell_id": cell, "machine_id": self.machine[cell],
                                                        "idea": f"late {i} {n}", "impl_date": TODAY, "implemented_by": "Shop Worker",
                                                        "action": "submit"})
                check(f"late submit {i}", s, (302,))

        started = time.perf_counter()
        with ThreadPoolExecutor(len(more) + 1) as pool:
            futures = [pool.submit(admin_import)] + [pool.submit(late_submit, i) for i in range(len(more))]
            for f in futures:
                f.result()
        self.report("Import check + submit", more + [admin], started)
        self.assertEqual(errors, [])
        c = self.db()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], total + 30)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens WHERE imported = 1").fetchone()[0], 0,
                         "an import CHECK saved data")
        self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        c.close()
        print()


if __name__ == "__main__":
    unittest.main()
