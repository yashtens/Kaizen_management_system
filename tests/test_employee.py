# -*- coding: utf-8 -*-
"""
Employee login (added 2026-12-23): given by a Supervisor to an employee working under them.

- Only the Supervisor gives it (menu "Employees"); always the Supervisor's own department.
- An Employee only fills kaizens and sees their OWN kaizens (Home, New kaizen, My Kaizens).
  Every other page answers 403, even when the address is typed.
- An Employee's kaizen goes the normal way: HOD of the department first, then Admin.
- Admin sees Employee logins on the Logins page and can move one to another Supervisor or delete it,
  but cannot create one. A Supervisor who still has Employee logins cannot be deleted or given
  another role; when the Supervisor's department changes, the Employees move with them.
The rows are made up - no real data is stored in the tests.
"""
import io
import os
import re
import sqlite3
import unittest

from openpyxl import Workbook
from werkzeug.security import generate_password_hash

import test_smoke
from kaizen import create_app

EMP_PAGES = ["/", "/kaizen/new", "/my", "/change-password"]
NOT_FOR_EMP = ["/register", "/dashboard", "/dashboard/data", "/reports/", "/reports/register.xlsx", "/import/",
               "/approvals/", "/settings/", "/settings/users", "/audit", "/team/", "/team/new"]


class EmployeeTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        # Supervisors are stored as role 'employee' (see permissions.py)
        for code, name, cell in [("S1", "Core Supervisor", self.cell), ("S2", "Fettling Supervisor", self.other_cell),
                                 ("S0", "No Dept Supervisor", None)]:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                         "must_change_password) VALUES (?, ?, ?, 'employee', ?, 1, 0)", (code, name, pw, cell))
        conn.commit()
        conn.close()

    # ---------------------------------------------------------------- helpers
    def one(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()

    def uid(self, code):
        return self.one("SELECT id FROM users WHERE emp_code = ?", (code,))[0]

    def add_employee(self, sup="S1", code="W1", name="Shop Worker", password="pass123"):
        """The Supervisor gives a login; the employee then sets a password (made ready for tests)."""
        r = self.client_for(sup).post("/team/new", data={"emp_code": code, "name": name, "password": password})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:500])
        conn = self.db()
        conn.execute("UPDATE users SET must_change_password = 0 WHERE emp_code = ?", (code,))
        conn.commit()
        conn.close()
        return self.uid(code)

    def submit_as(self, client, **over):
        r = client.post("/kaizen/new", data=self.form(action="submit", **over))
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:800])
        return self.one("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1")

    # ---------------------------------------------------------------- the Supervisor gives logins
    def test_only_supervisor_has_employees_menu(self):
        page = self.client_for("S1").get("/").get_data(as_text=True)
        self.assertIn('href="/team/"', page)
        self.assertEqual(self.client_for("S1").get("/team/").status_code, 200)
        for code in ("H1", "admin", "C1"):
            c = self.client_for(code)
            self.assertNotIn('href="/team/"', c.get("/").get_data(as_text=True), code)
            self.assertEqual(c.get("/team/").status_code, 403, code)
            self.assertEqual(c.post("/team/new", data={"emp_code": "X", "name": "X"}).status_code, 403, code)

    def test_supervisor_adds_an_employee_login(self):
        sup = self.client_for("S1")
        r = sup.post("/team/new", data={"emp_code": "W1", "name": "shop worker", "password": ""}, follow_redirects=True)
        page = r.get_data(as_text=True)
        temp = re.search(r"Temporary password: (Kz@[0-9a-f]{6})", page)
        self.assertIsNotNone(temp, "an automatic password is shown to the Supervisor")
        row = self.one("SELECT * FROM users WHERE emp_code = 'W1'")
        self.assertEqual((row["role"], row["cell_id"], row["supervisor_id"], row["can_download"],
                          row["must_change_password"], row["name"]),
                         ("worker", self.cell, self.uid("S1"), 0, 1, "Shop Worker"))
        self.assertIn("Shop Worker", page)                                  # listed on the Employees page
        # the employee logs in with it and must set a new password first
        c = self.app.test_client()
        r = c.post("/login", data={"emp_code": "W1", "password": temp.group(1)})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/change-password", c.get("/").headers["Location"])
        # same code twice / short password / no name are refused, nothing saved
        for data, msg in [({"emp_code": "W1", "name": "Again"}, "This employee code already exists."),
                          ({"emp_code": "H1", "name": "Hod Code"}, "This employee code already exists."),
                          ({"emp_code": "W2", "name": "Short", "password": "123"}, "at least 6 characters"),
                          ({"emp_code": "W3", "name": ""}, "Name is required.")]:
            self.assertIn(msg, sup.post("/team/new", data=data).get_data(as_text=True))
        self.assertEqual(self.one("SELECT COUNT(*) FROM users WHERE role = 'worker'")[0], 1)
        # an audit line says who gave it
        self.assertIsNotNone(self.one("SELECT 1 FROM audit_log WHERE action = 'create' AND entity = 'user' "
                                      "AND entity_id = ? AND emp_code = 'S1'", (str(self.uid("W1")),)))

    def test_supervisor_without_department_cannot_add(self):
        c = self.client_for("S0")
        r = c.post("/team/new", data={"emp_code": "W9", "name": "No Dept"}, follow_redirects=True)
        self.assertIn("Your login has no department", r.get_data(as_text=True))
        self.assertIsNone(self.one("SELECT 1 FROM users WHERE emp_code = 'W9'"))

    def test_supervisor_manages_only_own_employees(self):
        w1 = self.add_employee("S1", "W1")
        w2 = self.add_employee("S2", "W2", "Fettling Worker")
        s1 = self.client_for("S1")
        page = s1.get("/team/").get_data(as_text=True)
        self.assertIn("Shop Worker", page)
        self.assertNotIn("Fettling Worker", page)
        self.assertEqual(s1.get(f"/team/{w2}").status_code, 404)              # another Supervisor's employee
        self.assertEqual(s1.post(f"/team/{w2}", data={"op": "reset"}).status_code, 404)
        self.assertEqual(s1.get(f"/team/{self.uid('H1')}").status_code, 404)  # not an employee login at all
        # reset password: shown once, must be changed, pending "forgot password" request closed
        conn = self.db()
        conn.execute("INSERT INTO password_requests(emp_code) VALUES ('W1')")
        conn.commit()
        conn.close()
        self.assertIn("Asked for a new password", s1.get("/team/").get_data(as_text=True))
        r = s1.post(f"/team/{w1}", data={"op": "reset", "new_password": "fresh123"}, follow_redirects=True)
        self.assertIn("fresh123", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT must_change_password FROM users WHERE id = ?", (w1,))[0], 1)
        self.assertEqual(self.one("SELECT status FROM password_requests WHERE emp_code = 'W1'")[0], "Done")
        # switch the login off: the employee can no longer log in, and an open session ends
        emp = self.app.test_client()
        emp.post("/login", data={"emp_code": "W1", "password": "fresh123"})
        s1.post(f"/team/{w1}", data={"op": "save", "name": "Shop Worker"})        # "active" not ticked
        self.assertEqual(self.one("SELECT active FROM users WHERE id = ?", (w1,))[0], 0)
        self.assertEqual(emp.get("/my").status_code, 302)                         # sent to the login page
        r = self.app.test_client().post("/login", data={"emp_code": "W1", "password": "fresh123"},
                                        follow_redirects=True)
        self.assertIn("deactivated", r.get_data(as_text=True))
        # the role or department cannot be changed through the Supervisor's form
        s1.post(f"/team/{w1}", data={"op": "save", "name": "Shop Worker", "active": "1", "role": "admin",
                                     "cell_id": self.other_cell, "can_download": "1"})
        row = self.one("SELECT role, cell_id, can_download, active FROM users WHERE id = ?", (w1,))
        self.assertEqual(tuple(row), ("worker", self.cell, 0, 1))

    # ---------------------------------------------------------------- what an Employee can do
    def test_employee_only_fills_and_sees_own_kaizens(self):
        self.add_employee("S1", "W1")
        emp = self.client_for("W1")
        for url in EMP_PAGES:
            self.assertEqual(emp.get(url).status_code, 200, url)
        for url in NOT_FOR_EMP:
            self.assertEqual(emp.get(url).status_code, 403, url)
        home = emp.get("/").get_data(as_text=True)
        for hidden in ('href="/register"', 'href="/dashboard"', 'href="/reports/"', 'href="/team/"',
                       'href="/import/"', 'href="/approvals/"', "Top departments"):
            self.assertNotIn(hidden, home, hidden)
        self.assertIn("Supervisor: Core Supervisor", home)                       # user menu
        # the form is locked to the own department and already carries the employee's name
        form = emp.get("/kaizen/new").get_data(as_text=True)
        self.assertIn("Your own department.", form)
        self.assertRegex(form, r'name="implemented_by"[^>]*value="Shop Worker"')

        # someone else's approved kaizen: its page stays closed and the search box (Ctrl+K) does not
        # list it, but it CAN be copied for horizontal deployment (copy box suggestions + Copy button)
        other = self.submit_as(self.client_for("E2"), cell_id=self.other_cell, part_machine="Trim press die",
                               idea="Guide pin on trim die")
        pending = self.submit_as(self.client_for("E2"), cell_id=self.other_cell, part_machine="Trim press pending")
        conn = self.db()
        conn.execute("UPDATE kaizens SET status = 'Approved' WHERE id = ?", (other["id"],))
        conn.commit()
        conn.close()
        self.assertEqual(emp.get(f"/kaizen/{other['id']}").status_code, 403)
        self.assertEqual(emp.get("/api/kaizen-search?q=Trim").get_json(), [])
        copy_hits = emp.get("/api/kaizen-search?for=copy&q=Trim").get_json()
        self.assertEqual([h["kaizen_no"] for h in copy_hits], [other["kaizen_no"]])   # not the pending one
        r = emp.get(f"/kaizen/new?copy={other['kaizen_no']}").get_data(as_text=True)
        self.assertIn(f"Details copied from {other['kaizen_no']}", r)
        self.assertIn("Guide pin on trim die", r)
        self.assertIn(f'name="copied_from_id" value="{other["id"]}"', r)
        self.assertRegex(r, r'name="implemented_by"[^>]*value="Shop Worker"')      # still the employee's name
        # someone else's kaizen that is not approved yet: not copyable, "not found"
        r = emp.get(f"/kaizen/new?copy={pending['kaizen_no']}").get_data(as_text=True)
        self.assertIn("not found", r)
        self.assertIn("not found", emp.get(f"/kaizen/new?copy_id={pending['id']}").get_data(as_text=True))

        # own kaizen: department forced to the own one even if another is sent
        k = self.submit_as(emp, cell_id=self.other_cell, implemented_by="Shop Worker")
        self.assertEqual((k["cell_id"], k["status"], k["owner_id"], k["hod_approved_at"]),
                         (self.cell, "Submitted", self.uid("W1"), None))
        self.assertEqual(emp.get(f"/kaizen/{k['id']}").status_code, 200)
        self.assertIn(k["kaizen_no"], emp.get("/my").get_data(as_text=True))
        self.assertIn('href="/my"', emp.get(f"/kaizen/{k['id']}").get_data(as_text=True))   # back link, not Register
        # an Employee never approves
        self.assertEqual(emp.post(f"/approvals/{k['id']}/approve").status_code, 403)
        conn = self.db()
        conn.execute("UPDATE kaizens SET status = 'Approved' WHERE id = ?", (k["id"],))
        conn.commit()
        conn.close()
        self.assertEqual(len(emp.get("/api/kaizen-search?q=Cylinder").get_json()), 1)  # own approved: found

    def test_employee_kaizen_goes_hod_then_admin(self):
        self.add_employee("S1", "W1")
        emp = self.client_for("W1")
        k = self.submit_as(emp, implemented_by="Shop Worker")
        kid = k["id"]
        # HOD of the department sees it; Admin's Approve stays locked until the HOD approves
        hod = self.client_for("H1")
        self.assertIn(k["kaizen_no"], hod.get("/approvals/").get_data(as_text=True))
        admin = self.client_for("admin")
        admin.post(f"/approvals/{kid}/approve")
        self.assertEqual(self.one("SELECT status FROM kaizens WHERE id = ?", (kid,))[0], "Submitted")
        self.assertIsNone(self.one("SELECT hod_approved_at FROM kaizens WHERE id = ?", (kid,))[0])
        # HOD returns it -> the employee corrects and submits again -> back at the HOD
        hod.post(f"/approvals/{kid}/return", data={"remarks": "Add the before photo"})
        self.assertEqual(self.one("SELECT status FROM kaizens WHERE id = ?", (kid,))[0], "Returned")
        self.assertIn("Add the before photo", emp.get("/my").get_data(as_text=True))
        row = self.one("SELECT row_version FROM kaizens WHERE id = ?", (kid,))
        r = emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=row[0],
                                                          implemented_by="Shop Worker"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.one("SELECT status FROM kaizens WHERE id = ?", (kid,))[0], "Submitted")
        # HOD approves -> waiting for Admin -> Admin gives the final approval
        hod.post(f"/approvals/{kid}/approve", data={"remarks": "OK"})
        row = self.one("SELECT status, hod_approved_by FROM kaizens WHERE id = ?", (kid,))
        self.assertEqual(tuple(row), ("Submitted", self.uid("H1")))
        self.assertEqual(emp.get(f"/kaizen/{kid}/edit").status_code, 403)    # locked once the HOD approved
        admin.post(f"/approvals/{kid}/approve")
        self.assertEqual(self.one("SELECT status FROM kaizens WHERE id = ?", (kid,))[0], "Approved")

    def test_supervisor_follows_own_employees_kaizens_only(self):
        self.add_employee("S1", "W1")
        self.add_employee("S2", "W2", "Fettling Worker")
        k1 = self.submit_as(self.client_for("W1"))
        k2 = self.submit_as(self.client_for("W2"), part_machine="Trim press die")
        s1 = self.client_for("S1")
        page = s1.get("/team/").get_data(as_text=True)
        self.assertIn(k1["kaizen_no"], page)
        self.assertNotIn(k2["kaizen_no"], page)
        self.assertEqual(s1.get(f"/kaizen/{k1['id']}").status_code, 200)
        self.assertEqual(s1.get(f"/kaizen/{k2['id']}").status_code, 403)
        self.assertEqual(s1.get(f"/kaizen/{k1['id']}/edit").status_code, 403)   # follows, does not edit
        # the employee's draft stays private
        self.client_for("W1").post("/kaizen/new", data=self.form(action="draft"))
        draft = self.one("SELECT id FROM kaizens WHERE status = 'Draft' ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual(s1.get(f"/kaizen/{draft}").status_code, 403)

    # ---------------------------------------------------------------- Admin
    def test_admin_sees_moves_and_protects_employee_logins(self):
        w1 = self.add_employee("S1", "W1")
        s1, s2 = self.uid("S1"), self.uid("S2")
        admin = self.client_for("admin")
        page = admin.get("/settings/users").get_data(as_text=True)
        self.assertIn("Shop Worker", page)
        self.assertIn("Supervisor: Core Supervisor", page)
        # Admin cannot create an Employee login (only a Supervisor gives it)
        self.assertNotIn('value="worker"', admin.get("/settings/users/new").get_data(as_text=True))
        admin.post("/settings/users/new", data={"emp_code": "W5", "name": "Admin Worker", "role": "worker",
                                                "cell_id": self.cell, "password": "start123"})
        self.assertIsNone(self.one("SELECT 1 FROM users WHERE emp_code = 'W5'"))
        # move the employee to the Fettling Supervisor: the department follows
        form = admin.get(f"/settings/users/{w1}").get_data(as_text=True)
        self.assertIn('name="supervisor_id"', form)
        admin.post(f"/settings/users/{w1}", data={"name": "Shop Worker", "role": "worker", "supervisor_id": s2,
                                                  "active": "1", "can_download": "1"})
        row = self.one("SELECT supervisor_id, cell_id, can_download, role FROM users WHERE id = ?", (w1,))
        self.assertEqual(tuple(row), (s2, self.other_cell, 0, "worker"))
        # a Supervisor with employees cannot be deleted or made HOD ...
        r = admin.post(f"/settings/users/{s2}/delete", follow_redirects=True)
        self.assertIn("still has 1 employee login", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT active FROM users WHERE id = ?", (s2,))[0], 1)
        r = admin.post(f"/settings/users/{s2}", data={"name": "Fettling Supervisor", "role": "hod",
                                                      "cell_id": self.other_cell, "active": "1"}, follow_redirects=True)
        self.assertIn("still has 1 employee login", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT role FROM users WHERE id = ?", (s2,))[0], "employee")
        # ... and when the Supervisor moves to another department, the employees move too
        admin.post(f"/settings/users/{s2}", data={"name": "Fettling Supervisor", "role": "employee",
                                                  "cell_id": self.e1_cell, "active": "1"})
        self.assertEqual(self.one("SELECT cell_id FROM users WHERE id = ?", (w1,))[0], self.e1_cell)
        # S1 has no employees left: may be deleted
        admin.post(f"/settings/users/{s1}/delete")
        self.assertIsNone(self.one("SELECT 1 FROM users WHERE id = ? AND IFNULL(signup_status, '') <> 'Deleted'",
                                   (s1,)))
        # Admin can delete the Employee login
        admin.post(f"/settings/users/{w1}/delete")
        self.assertIsNone(self.one("SELECT 1 FROM users WHERE id = ? AND IFNULL(signup_status, '') <> 'Deleted'",
                                   (w1,)))

    def test_bulk_import_does_not_change_employee_logins(self):
        self.add_employee("S1", "W1")
        wb = Workbook()
        ws = wb.active
        ws.append(["Emp Code", "Name", "Department", "Role"])
        ws.append(["W1", "Renamed", "Core Shop", "HOD"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r = self.client_for("admin").post("/settings/users/import",
                                          data={"file": (buf, "users.xlsx"), "initial_password": "start123"},
                                          content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("is an Employee login given by a Supervisor", r.get_data(as_text=True))
        self.assertEqual(tuple(self.one("SELECT role, name FROM users WHERE emp_code = 'W1'")),
                         ("worker", "Shop Worker"))


class UpgradeTest(unittest.TestCase):
    """An existing database (users table without the Employee role) is upgraded safely."""

    def test_old_database_is_upgraded_and_backed_up(self):
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "old.db")
            conn = sqlite3.connect(path)
            conn.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, emp_code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    name TEXT NOT NULL, password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'hod', 'coordinator', 'admin')),
                    cell_id INTEGER, can_download INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
                    must_change_password INTEGER NOT NULL DEFAULT 1, failed_logins INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT, last_login TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')));
                INSERT INTO users(id, emp_code, name, password_hash, role) VALUES (1, 'admin', 'Administrator', 'x', 'admin');
                INSERT INTO users(id, emp_code, name, password_hash, role) VALUES (7, 'H7', 'Old Hod', 'x', 'hod');
                INSERT INTO users(id, emp_code, name, password_hash, role) VALUES (9, 'gone', 'Gone', 'x', 'hod');
                DELETE FROM users WHERE id = 9;
            """)
            conn.commit()
            conn.close()
            create_app({"TESTING": True, "SECRET_KEY": "t", "DATABASE": path,
                        "UPLOAD_FOLDER": os.path.join(tmp, "up")})
            conn = sqlite3.connect(path)
            self.assertEqual(conn.execute("SELECT id, emp_code, role FROM users ORDER BY id").fetchall(),
                             [(1, "admin", "admin"), (7, "H7", "hod")])
            cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
            self.assertIn("supervisor_id", cols)
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role) VALUES ('W1', 'W', 'x', 'worker')")
            # a new login never gets the id of a deleted one
            self.assertGreater(conn.execute("SELECT id FROM users WHERE emp_code = 'W1'").fetchone()[0], 9)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            conn.close()
            backups = os.listdir(os.path.join(tmp, "before-upgrade"))
            self.assertEqual(len(backups), 1)
            # starting again changes nothing and makes no second backup
            create_app({"TESTING": True, "SECRET_KEY": "t", "DATABASE": path,
                        "UPLOAD_FOLDER": os.path.join(tmp, "up")})
            self.assertEqual(len(os.listdir(os.path.join(tmp, "before-upgrade"))), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
