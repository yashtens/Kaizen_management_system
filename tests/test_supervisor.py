# -*- coding: utf-8 -*-
"""
Supervisor login (added 2026-12-23): a third login type, given by Admin, for one department.

A Supervisor sees Home, New kaizen, My Kaizens, Register, Dashboard, Reports (own department)
and Import Excel - nothing else (no approvals, settings or logins).
Kaizens and imported rows are always of the Supervisor's own department and go HOD -> Admin;
a Supervisor's import never approves, deletes or adds departments.
The rows are made up - no real data is stored in the tests.
"""
import io
import re
import unittest
from datetime import datetime

from openpyxl import Workbook, load_workbook
from werkzeug.security import generate_password_hash

import test_smoke
from test_import_page import register_xlsx

SUP_PAGES = ["/", "/kaizen/new", "/my", "/register", "/dashboard", "/reports/", "/import/"]
NOT_FOR_SUP = ["/approvals/", "/settings/", "/settings/users", "/settings/users/new", "/audit"]


class SupervisorTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        # A Supervisor is stored as role 'employee' (the role names the database allows)
        for code, name, cell, active in [("S1", "Core Supervisor", self.cell, 1),
                                         ("S2", "Fettling Supervisor", self.other_cell, 1),
                                         ("S3", "Left Supervisor", self.cell, 0)]:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, active, "
                         "must_change_password) VALUES (?, ?, ?, 'employee', ?, 1, ?, 0)", (code, name, pw, cell, active))
        conn.commit()
        conn.close()

    def one(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()

    def last(self):
        return self.one("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1")

    # ---------------------------------------------------------------- logins
    def test_admin_gives_a_supervisor_login(self):
        admin = self.client_for("admin")
        page = admin.get("/settings/users/new").get_data(as_text=True)
        self.assertIn('<option value="employee"', page)
        self.assertIn(">Supervisor</option>", page)
        base = {"emp_code": "S9", "name": "New Supervisor", "role": "employee", "password": "start123",
                "can_download": "1"}
        r = admin.post("/settings/users/new", data=base)
        self.assertIn("A Supervisor must have a department.", r.get_data(as_text=True))
        self.assertIsNone(self.one("SELECT id FROM users WHERE emp_code = 'S9'"))
        admin.post("/settings/users/new", data=dict(base, cell_id=self.cell))
        row = self.one("SELECT role, cell_id FROM users WHERE emp_code = 'S9'")
        self.assertEqual(tuple(row), ("employee", self.cell))
        r = self.app.test_client().post("/login", data={"emp_code": "S9", "password": "start123"})
        self.assertEqual(r.status_code, 302)                       # logs in (then must change the password)

        # Bulk import: "Supervisor" rows are taken, but only with a department
        wb = Workbook()
        ws = wb.active
        ws.append(["Emp Code", "Name", "Department", "Role"])
        ws.append(["S10", "Bulk Supervisor", "Core Shop", "Supervisor"])
        ws.append(["S11", "No Dept Supervisor", "", "Supervisor"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r = admin.post("/settings/users/import", data={"file": (buf, "users.xlsx"), "initial_password": "start123"},
                       content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("a Supervisor needs a department", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT role FROM users WHERE emp_code = 'S10'")[0], "employee")
        self.assertIsNone(self.one("SELECT id FROM users WHERE emp_code = 'S11'"))

    def test_deactivated_supervisor_cannot_log_in(self):
        r = self.app.test_client().post("/login", data={"emp_code": "S3", "password": "pass123"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("This account is deactivated", r.get_data(as_text=True))

    # ---------------------------------------------------------------- what a Supervisor sees
    def test_supervisor_pages_and_menu(self):
        sup = self.client_for("S1")
        for url in SUP_PAGES:
            with self.subTest(url=url):
                self.assertEqual(sup.get(url).status_code, 200)
        for url in NOT_FOR_SUP:
            with self.subTest(url=url):
                self.assertEqual(sup.get(url).status_code, 403)
        home = sup.get("/").get_data(as_text=True)
        menu = home.split('class="sidebar-nav"')[1].split("</nav>")[0]
        for link in ('href="/"', 'href="/my"', 'href="/register"', 'href="/dashboard"', 'href="/reports/"',
                     'href="/import/"'):
            self.assertIn(link, menu)
        for link in ('href="/approvals/"', 'href="/settings/"', 'href="/settings/users"', 'href="/audit"'):
            self.assertNotIn(link, menu)
        self.assertIn('href="/kaizen/new"', home)                  # the "New kaizen" button
        self.assertIn("Supervisor", home)                          # role shown in the user menu
        # HOD and coordinator still do not get Import Excel
        for code in ("H1", "C1"):
            self.assertEqual(self.client_for(code).get("/import/").status_code, 403)

    # ---------------------------------------------------------------- kaizens: own department, HOD first
    def test_supervisor_kaizen_is_own_department_and_goes_to_hod(self):
        sup = self.client_for("S1")
        form = sup.get("/kaizen/new").get_data(as_text=True)
        dept = form.split('id="cell_id"')[1].split("</select>")[0]
        self.assertIn(f'value="{self.cell}"', dept)
        self.assertNotIn(f'value="{self.other_cell}"', dept)        # only the own department is offered
        self.assertIn("Your own department (Supervisor login).", form)

        # Even a changed request cannot put it in another department
        sup.post("/kaizen/new", data=self.form(action="submit", cell_id=self.other_cell, part_machine="Sup part"))
        k = self.last()
        self.assertEqual(k["cell_id"], self.cell)
        self.assertEqual(k["status"], "Submitted")
        self.assertIsNone(k["hod_approved_at"])                     # waits for the HOD
        self.assertTrue(k["kaizen_no"])
        self.assertIn("Sup part", sup.get("/my").get_data(as_text=True))

        # The Supervisor cannot approve; Admin waits for the HOD; HOD then Admin approve
        self.assertEqual(sup.post(f"/approvals/{k['id']}/approve").status_code, 403)
        self.client_for("admin").post(f"/approvals/{k['id']}/approve")
        self.assertEqual(self.last()["status"], "Submitted")
        self.assertIn("Sup part", self.client_for("H1").get("/approvals/").get_data(as_text=True))
        self.client_for("H1").post(f"/approvals/{k['id']}/approve")
        self.client_for("admin").post(f"/approvals/{k['id']}/approve")
        self.assertEqual(self.last()["status"], "Approved")

    def test_supervisor_reports_cover_own_department_only(self):
        # one approved kaizen in Core Shop (S1's) and one in Fettling (S2's)
        for code, hod in (("S1", "H1"), ("S2", "E2")):
            self.client_for(code).post("/kaizen/new", data=self.form(
                action="submit", part_machine=f"Report part {code}"))
            kid = self.last()["id"]
            self.client_for(hod).post(f"/approvals/{kid}/approve")
            self.client_for("admin").post(f"/approvals/{kid}/approve")
            self.assertEqual(self.last()["status"], "Approved")
        r = self.client_for("S1").get("/reports/register.xlsx")
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.data)).active
        text = " ".join(str(c) for row in ws.iter_rows(values_only=True) for c in row if c is not None)
        self.assertIn("Report part S1", text)
        self.assertNotIn("Report part S2", text)

    # ---------------------------------------------------------------- Import Excel
    def upload(self, client, mode="add", buf=None):
        return client.post("/import/check", data={"file": (buf or self.sup_xlsx(), "register.xlsx"), "mode": mode},
                           content_type="multipart/form-data")

    @staticmethod
    def sup_xlsx():
        # Core Shop row, Fettling row (not S1's), row without department, row without date (skipped)
        return register_xlsx(extra_rows=[
            [4, "", "Core Shooter-2", "P", "JH", "Productivity", "Idea four", "b", "a", "c",
             datetime(2025, 6, 2), "Ramesh Patil", 0, 0, "No", None, None],
            [5, "Brand New Dept", "Core Shooter-2", "P", "JH", "Productivity", "Idea five", "b", "a", "c",
             datetime(2025, 6, 3), "Ramesh Patil", 0, 0, "No", None, None]])

    @staticmethod
    def token_of(html):
        return re.search(r'name="token" value="([0-9a-f]{16})"', html).group(1)

    def test_supervisor_import_is_own_department_and_waits_for_hod(self):
        # Admin imported the register earlier (approved rows) - a Supervisor must never delete them
        admin = self.client_for("admin")
        admin.post("/import/confirm", data={"token": self.token_of(self.upload(admin).get_data(as_text=True))})
        earlier = self.one("SELECT COUNT(*) FROM kaizens WHERE imported = 1")[0]
        self.assertGreater(earlier, 0)
        cells_before = self.one("SELECT COUNT(*) FROM cells")[0]
        before = self.one("SELECT MAX(id) FROM kaizens")[0]

        sup = self.client_for("S1")
        page = sup.get("/import/").get_data(as_text=True)
        self.assertNotIn('value="replace"', page)                    # no "replace" choice for a Supervisor
        self.assertIn("Imported kaizens go to the HOD for approval", page)
        r = self.upload(sup, mode="replace", buf=register_xlsx(extra_rows=[
            [4, "Core Shop", "Core Shooter-2", "P", "JH", "Productivity", "Idea new four", "b", "a", "c",
             datetime(2025, 6, 2), "Ramesh Patil", 0, 0, "No", None, None]]))     # tries "replace": refused
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Not your department", html)                  # the FETLING row
        token = self.token_of(html)
        self.assertEqual(self.client_for("admin").get(f"/import/report/{token}.xlsx").status_code, 200)
        self.assertEqual(self.client_for("S2").get(f"/import/report/{token}.xlsx").status_code, 403)
        sup.post("/import/confirm", data={"token": token})

        self.assertEqual(self.one("SELECT COUNT(*) FROM kaizens WHERE imported = 1")[0], earlier)  # nothing deleted
        new = self.db().execute("SELECT * FROM kaizens WHERE id > ?", (before,)).fetchall()
        self.assertEqual([k["idea"] for k in new], ["Idea new four"])      # earlier rows are duplicates
        k = new[0]
        self.assertEqual((k["cell_id"], k["status"], k["imported"], k["created_by"]),
                         (self.cell, "Submitted", 0, self.one("SELECT id FROM users WHERE emp_code = 'S1'")[0]))
        self.assertIsNone(k["hod_approved_at"])
        self.assertTrue(k["kaizen_no"])
        self.assertIn("Idea new four", self.client_for("H1").get("/approvals/").get_data(as_text=True))

        # Blank department -> own department; unknown department -> not added, row skipped
        sup.post("/import/confirm", data={"token": self.token_of(self.upload(sup).get_data(as_text=True))})
        ideas = {r["idea"]: r for r in self.db().execute("SELECT * FROM kaizens WHERE created_by = "
                                                          "(SELECT id FROM users WHERE emp_code = 'S1')")}
        self.assertIn("Idea four", ideas)
        self.assertEqual(ideas["Idea four"]["cell_id"], self.cell)
        self.assertNotIn("Idea five", ideas)
        self.assertEqual(self.one("SELECT COUNT(*) FROM cells")[0], cells_before)   # no department added
        nos = [r[0] for r in self.db().execute("SELECT kaizen_no FROM kaizens WHERE kaizen_no IS NOT NULL")]
        self.assertEqual(len(nos), len(set(nos)))                    # numbers stay unique

        # Recent imports: a Supervisor sees the own imports only
        hist = sup.get("/import/").get_data(as_text=True)
        self.assertIn("Core Supervisor", hist)
        self.assertNotIn("Administrator", hist.split("Recent imports")[1] if "Recent imports" in hist else "")


if __name__ == "__main__":
    unittest.main()
