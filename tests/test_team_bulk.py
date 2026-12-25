# -*- coding: utf-8 -*-
"""
Supervisor: add many Employee logins at once (2026-12-24) - next to adding them one by one.
Paste a list (code, name per line - also copied straight from Excel) or upload an Excel file.
All names and codes are made up.
"""
import io
import re
import unittest

from openpyxl import Workbook, load_workbook
from werkzeug.security import generate_password_hash

import test_smoke
import test_ui
import test_voice


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


class TeamBulkTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        for code, name, cell in [("S1", "Core Supervisor", self.cell), ("S2", "Fettling Supervisor", self.other_cell),
                                 ("S0", "No Dept Supervisor", None)]:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                         "must_change_password) VALUES (?, ?, ?, 'employee', ?, 1, 0)", (code, name, pw, cell))
        conn.commit()
        conn.close()

    def rows(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def workers(self):
        return {r[0]: r[1:] for r in self.rows(
            "SELECT w.emp_code, w.name, w.role, w.cell_id, s.emp_code, w.must_change_password, w.can_download "
            "FROM users w JOIN users s ON s.id = w.supervisor_id WHERE w.role = 'worker'")}

    def post(self, client, **data):
        files = "file" in data
        return client.post("/team/bulk", data=data, content_type="multipart/form-data" if files else None)

    # ---------------------------------------------------------------- paste a list
    def test_paste_a_list_gives_every_employee_a_login(self):
        s1 = self.client_for("S1")
        text = "Emp Code, Name\n1023, ramesh patil\n1045\tSunita Jadhav\n1050 Anil Kumar More\n\n0777;Leading Zero"
        r = self.post(s1, names=text)
        page = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Logins added: 4", page)
        got = self.workers()
        self.assertEqual(set(got), {"1023", "1045", "1050", "0777"})
        for code, (name, role, cell, sup, must_change, dl) in got.items():
            self.assertEqual((role, cell, sup, must_change, dl), ("worker", self.cell, "S1", 1, 0), code)
        self.assertEqual(got["1023"][0], "Ramesh Patil")
        self.assertEqual(got["1050"][0], "Anil Kumar More")
        # every employee can log in with the password shown once, and must change it first
        shown = dict(re.findall(r"<td>(\w+)</td><td>[^<]*</td><td><code>([^<]+)</code></td>", page))
        self.assertEqual(set(shown), set(got))
        anon = self.app.test_client()
        r = anon.post("/login", data={"emp_code": "1045", "password": shown["1045"]})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/change-password", anon.get("/my").headers["Location"])
        self.assertEqual(len(set(shown.values())), 4)                 # each their own password
        # shown on the Employees page of S1 only
        self.assertIn("Sunita Jadhav", s1.get("/team/").get_data(as_text=True))
        self.assertNotIn("Sunita Jadhav", self.client_for("S2").get("/team/").get_data(as_text=True))
        self.assertEqual(len(self.rows("SELECT 1 FROM audit_log WHERE action = 'create' AND entity = 'user'")), 4)

    def test_one_initial_password_for_everybody(self):
        r = self.post(self.client_for("S1"), names="2001, First Person\n2002, Second Person", password="Start123")
        page = r.get_data(as_text=True)
        self.assertIn("Everybody got the initial password you typed", page)
        self.assertNotIn("Start123", page)                             # never shown back
        self.assertEqual(self.app.test_client().post(
            "/login", data={"emp_code": "2002", "password": "Start123"}).status_code, 302)
        r = self.post(self.client_for("S1"), names="2003, Third", password="abc")
        self.assertIn("at least", r.get_data(as_text=True))
        self.assertNotIn("2003", self.workers())

    # ---------------------------------------------------------------- Excel
    def test_excel_file_with_or_without_headings(self):
        s1 = self.client_for("S1")
        self.post(s1, file=(xlsx([["Sr", "Emp Code", "Name"], [1, 3001.0, "excel person one"],
                                  [2, "3002", "Excel Person Two"], [3, None, None]]), "list.xlsx"))
        self.post(s1, file=(xlsx([[4001, "No Heading One"], ["4002", "No Heading Two"]]), "plain.xlsx"))
        got = self.workers()
        self.assertEqual(set(got), {"3001", "3002", "4001", "4002"})
        self.assertEqual(got["3001"][0], "Excel Person One")

    def test_blank_template_can_be_filled_and_uploaded(self):
        s1 = self.client_for("S1")
        r = s1.get("/team/template.xlsx")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        ws = wb.active
        self.assertEqual([c.value for c in ws[1]], ["Emp Code", "Name"])
        ws.append(["0055", "Template Person"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        self.post(s1, file=(buf, "filled.xlsx"))
        self.assertEqual(self.workers()["0055"][0], "Template Person")

    # ---------------------------------------------------------------- problems
    def test_problem_lines_are_reported_and_the_rest_added(self):
        page = self.post(self.client_for("S1"), names="\n".join([
            "5001, Good One", "H1, Takes The Hod Code", "5002", "5001, Same Code Again",
            "X" * 31 + ", Too Long Code", "5003, Good Two"])).get_data(as_text=True)
        self.assertIn("Logins added: 2", page)
        self.assertIn("Not added: 4", page)
        self.assertIn("H1 already has a login", page)
        self.assertIn("is in the list twice", page)
        self.assertIn("both needed", page)
        self.assertIn("longer than 30", page)
        self.assertEqual(set(self.workers()), {"5001", "5003"})
        self.assertEqual(self.rows("SELECT role, name FROM users WHERE emp_code = 'H1'")[0][:], ("hod", "Core Hod"))

    def test_limits_and_bad_files(self):
        s1 = self.client_for("S1")
        r = self.post(s1, names="\n".join(f"{6000 + i}, Person {i}" for i in range(101)))
        self.assertIn("At most 100 employees", r.get_data(as_text=True))
        self.assertIn("6000, Person 0", r.get_data(as_text=True))     # what was typed stays on screen
        self.assertEqual(self.workers(), {})
        self.assertIn("No employees found", self.post(s1, names="   ").get_data(as_text=True))
        self.assertIn(".xlsx", self.post(s1, file=(io.BytesIO(b"a,b"), "list.csv")).get_data(as_text=True))
        self.assertIn("could not be read",
                      self.post(s1, file=(io.BytesIO(b"not excel"), "list.xlsx")).get_data(as_text=True))
        self.assertEqual(self.workers(), {})

    # ---------------------------------------------------------------- who may
    def test_only_a_supervisor_with_a_department(self):
        for code in ("H1", "C1", "admin"):
            c = self.client_for(code)
            self.assertEqual(c.get("/team/bulk").status_code, 403, code)
            self.assertEqual(self.post(c, names="7001, Someone").status_code, 403, code)
        r = self.post(self.client_for("S0"), names="7002, Someone")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.workers(), {})

    def test_page_and_buttons(self):
        s1 = self.client_for("S1")
        self.assertIn("/team/bulk", s1.get("/team/").get_data(as_text=True))
        self.assertIn("/team/bulk", s1.get("/team/new").get_data(as_text=True))
        self.assertIn("कई कर्मचारी लॉगिन जोड़ें", s1.get("/team/bulk?lang=hi").get_data(as_text=True))


class TeamBulkPhoneTest(TeamBulkTest):
    """The page and its result list fit a 390 px phone screen (when Chrome / Edge can run headless)."""
    run_page = test_ui.UiBrowserTest.run_page

    @classmethod
    def setUpClass(cls):
        if not test_voice.browser():
            raise unittest.SkipTest("No Chrome / Edge that can run headless here – browser test skipped")

    def test_fits_a_phone(self):
        s1 = self.client_for("S1")
        for html in (s1.get("/team/bulk").get_data(as_text=True),
                     self.post(s1, names="8001, A Rather Long Employee Name For The Phone Screen\n8002, Second")
                     .get_data(as_text=True)):
            R = self.run_page(html, test_ui.OVERFLOW, phone=True)
            self.assertLessEqual(R["overflow"], 0, R["wide"])

    # the page tests already ran in TeamBulkTest
    test_paste_a_list_gives_every_employee_a_login = test_one_initial_password_for_everybody = None
    test_excel_file_with_or_without_headings = test_blank_template_can_be_filled_and_uploaded = None
    test_problem_lines_are_reported_and_the_rest_added = test_limits_and_bad_files = None
    test_only_a_supervisor_with_a_department = test_page_and_buttons = None


if __name__ == "__main__":
    unittest.main()
