# -*- coding: utf-8 -*-
"""
Who may open what - the complete table, page by page and login by login (added 2026-12-23).

Every route of the portal is listed below with the logins allowed to use it. The test opens each
page as a visitor without login and as each login type, and checks the answer:
  allowed      -> the page (200), or the expected code (e.g. 404 for a file that does not exist)
  not allowed  -> 403 "Not allowed"
  no login     -> sent to the login page
For pages that change something (POST), every login that is NOT allowed is tried and the database
must be exactly the same afterwards.

A NEW ROUTE MAKES THIS TEST FAIL until it is added to the table - so nobody forgets to decide who
may use it. Logins used: W1 Employee (under S1), S1 Supervisor, H1 HOD of Core Shop, E2 HOD of
Fettling (no download right), C1 Kaizen coordinator (old, like Admin), admin.
The rows are made up - no real data is stored in the tests.
"""
import unittest

from werkzeug.security import generate_password_hash

import test_smoke

LOGINS = ["W1", "S1", "H1", "E2", "C1", "admin"]
ALL = set(LOGINS)
NOT_EMPLOYEE = ALL - {"W1"}
APPROVERS = {"H1", "E2", "C1", "admin"}
MANAGERS = {"C1", "admin"}
DOWNLOAD = {"S1", "H1", "C1", "admin"}          # E2 has no download right; an Employee never
IMPORTERS = {"S1", "admin"}
PUBLIC = {"auth.login", "auth.forgot", "auth.signup", "auth.set_language", "auth.logout", "static"}

# (address, allowed logins, answer for allowed logins). {sub} etc. are filled in by setUp.
GET_TABLE = [
    ("/", ALL, 200),
    ("/my", ALL, 200),
    ("/kaizen/new", ALL, 200),
    ("/change-password", ALL, 200),
    ("/api/kaizen-search?q=ab", ALL, 200),
    ("/api/parts?q=ab", ALL, 200),
    ("/photo/0123456789abcdef0123456789abcdef.jpg", ALL, 404),
    ("/kaizen/{sub}", {"W1", "S1", "H1", "C1", "admin"}, 200),     # W1's submitted kaizen, Core Shop
    ("/kaizen/{sub}/edit", {"W1", "H1", "C1", "admin"}, 200),       # the Supervisor follows, does not edit
    ("/kaizen/{appr}", NOT_EMPLOYEE, 200),                          # approved kaizen of E2 (Fettling)
    ("/kaizen/{appr}/edit", {"E2", "C1", "admin"}, 200),
    ("/kaizen/{draft}", {"W1"}, 200),                               # drafts are private
    ("/kaizen/{draft}/edit", {"W1"}, 200),
    ("/kaizen/{sub}/sheet", {"W1", "S1", "H1", "C1", "admin"}, 200),   # printed idea sheet: same as viewing
    ("/kaizen/{appr}/sheet", NOT_EMPLOYEE, 200),
    ("/kaizen/{draft}/sheet", {"W1"}, 200),
    ("/kaizen/{w1appr}/correction", {"W1"}, 200),                   # own approved kaizen
    ("/register", NOT_EMPLOYEE, 200),
    ("/dashboard", NOT_EMPLOYEE, 200),
    ("/dashboard/data", NOT_EMPLOYEE, 200),
    ("/dashboard/version", NOT_EMPLOYEE, 200),
    ("/approvals/", APPROVERS, 200),
    ("/reports/", DOWNLOAD, 200),
    ("/reports/register.xlsx", DOWNLOAD, 200),
    ("/reports/summary.xlsx", DOWNLOAD, 200),
    ("/reports/dashboard-pdf", DOWNLOAD, 200),
    ("/import/", IMPORTERS, 200),
    ("/import/template.xlsx", IMPORTERS, 200),
    ("/import/report/0123456789abcdef.xlsx", IMPORTERS, 404),
    ("/team/", {"S1"}, 200),
    ("/team/new", {"S1"}, 200),
    ("/team/bulk", {"S1"}, 200),
    ("/team/template.xlsx", {"S1"}, 200),
    ("/team/{w1}", {"S1"}, 200),
    ("/settings/", MANAGERS, 200),
    ("/settings/language", MANAGERS, 200),
    ("/settings/masters/cells", MANAGERS, 200),
    ("/settings/password-requests", MANAGERS, 200),
    ("/settings/signups", MANAGERS, 200),
    ("/settings/targets", MANAGERS, 200),
    ("/settings/users", MANAGERS, 200),
    ("/settings/users/new", MANAGERS, 200),
    ("/settings/users/import", MANAGERS, 200),
    ("/settings/users/template.xlsx", MANAGERS, 200),
    ("/settings/users/{e2}", MANAGERS, 200),
    ("/settings/users/{admin}", {"admin"}, 200),                    # a coordinator cannot change Admin
    ("/audit", {"admin"}, 200),
]

# (address, form data, allowed logins). Only logins NOT allowed are tried here (the allowed ones are
# covered by the workflow tests); each must get 403 and change nothing.
POST_TABLE = [
    ("/approvals/{sub}/approve", {"remarks": "x"}, APPROVERS - {"E2"}),
    ("/approvals/{sub}/return", {"remarks": "x"}, APPROVERS - {"E2"}),
    ("/approvals/bulk-approve", {"ids": "{sub}"}, APPROVERS),
    ("/approvals/correction/{cr}/reject", {"remarks": "x"}, {"E2", "C1", "admin"}),
    ("/kaizen/{sub}/delete", {}, {"admin"}),
    ("/kaizen/{appr}/delete", {}, {"admin"}),
    ("/kaizen/{draft}/delete", {}, {"W1", "admin"}),
    ("/kaizen/bulk-delete", {"ids": "{sub}"}, {"admin"}),
    ("/kaizen/{sub}/edit", {"action": "approve", "idea": "changed"}, {"W1", "H1", "C1", "admin"}),
    ("/team/new", {"emp_code": "ZZ1", "name": "Zz"}, {"S1"}),
    ("/team/bulk", {"names": "ZZ3, Zz Three"}, {"S1"}),
    ("/team/{w1}", {"op": "reset"}, {"S1"}),
    ("/settings/users/new", {"emp_code": "ZZ2", "name": "Zz", "role": "admin", "password": "secret12"}, MANAGERS),
    ("/settings/users/{e2}", {"name": "Zz", "role": "admin", "active": "1"}, MANAGERS),
    ("/settings/users/{e2}/delete", {}, MANAGERS),
    ("/settings/users/{admin}", {"op": "reset"}, {"admin"}),
    ("/settings/masters/cells", {"op": "add", "names": "Zz Cell"}, MANAGERS),
    ("/settings/targets", {"fy": "2526", "t_2025-04": "5"}, MANAGERS),
    ("/settings/fy", {"fy": "2627"}, MANAGERS),
    ("/settings/language", {"default_language": "hi"}, MANAGERS),
    ("/settings/signups", {"op": "approve", "id": "1"}, MANAGERS),
    ("/settings/password-requests", {"id": "1"}, MANAGERS),
    ("/import/check", {}, IMPORTERS),
    ("/import/confirm", {"token": "0123456789abcdef"}, IMPORTERS),
    ("/import/cancel", {"token": "0123456789abcdef"}, IMPORTERS),
]


class AccessMatrixTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        s1 = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                          "must_change_password) VALUES ('S1', 'Core Supervisor', ?, 'employee', ?, 1, 0)",
                          (pw, self.cell)).lastrowid
        conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, supervisor_id, "
                     "must_change_password) VALUES ('W1', 'Shop Worker', ?, 'worker', ?, ?, 0)", (pw, self.cell, s1))
        ids = {r[0]: r[1] for r in conn.execute("SELECT emp_code, id FROM users")}
        rows = {  # key: (status, cell, owner)
            "sub": ("Submitted", self.cell, ids["W1"]),
            "appr": ("Approved", self.other_cell, ids["E2"]),
            "draft": ("Draft", self.cell, ids["W1"]),
            "w1appr": ("Approved", self.cell, ids["W1"]),
        }
        self.ids = {"w1": ids["W1"], "e2": ids["E2"], "admin": ids["admin"]}
        for n, (key, (status, cell, owner)) in enumerate(rows.items(), start=1):
            kid = conn.execute(
                "INSERT INTO kaizens(kaizen_no, no_fy, no_seq, status, cell_id, owner_id, created_by, part_machine, "
                "idea, impl_date, month_key, implemented_by) VALUES (?, '2627', ?, ?, ?, ?, ?, 'Part', 'Idea', "
                "'2026-12-01', '2026-12', 'Someone')",
                (None if status == "Draft" else f"KZ-2627-{n:04d}", n, status, cell, owner, owner)).lastrowid
            self.ids[key] = kid
        self.ids["cr"] = conn.execute("INSERT INTO correction_requests(kaizen_id, requested_by, request_text) "
                                      "VALUES (?, ?, 'Please fix')", (self.ids["appr"], ids["E2"])).lastrowid
        conn.execute("INSERT INTO password_requests(emp_code) VALUES ('W1')")
        conn.commit()
        conn.close()
        self.clients = {code: self.client_for(code) for code in LOGINS}

    def url(self, template):
        return template.format(**self.ids)

    def snapshot(self):
        """Everything a refused action could have changed."""
        conn = self.db()
        try:
            return {
                "users": conn.execute("SELECT id, emp_code, name, role, cell_id, active, can_download, password_hash, "
                                      "must_change_password, supervisor_id FROM users ORDER BY id").fetchall(),
                "kaizens": conn.execute("SELECT id, status, idea, cell_id, hod_approved_at, approved_at, row_version "
                                        "FROM kaizens ORDER BY id").fetchall(),
                "corrections": conn.execute("SELECT id, status FROM correction_requests").fetchall(),
                "cells": conn.execute("SELECT id, name, active FROM cells ORDER BY id").fetchall(),
                "targets": conn.execute("SELECT * FROM monthly_targets").fetchall(),
                "settings": conn.execute("SELECT * FROM app_settings ORDER BY key").fetchall(),
                "password_requests": conn.execute("SELECT id, status FROM password_requests").fetchall(),
            }
        finally:
            conn.close()

    # ---------------------------------------------------------------- the table is complete
    def test_every_route_is_in_the_table(self):
        listed = {self.app.url_map.bind("localhost").match(self.url(u).split("?")[0])[0] for u, _a, _c in GET_TABLE}
        listed |= {self.app.url_map.bind("localhost").match(self.url(u), method="POST")[0] for u, _d, _a in POST_TABLE}
        missing = sorted(r.endpoint for r in self.app.url_map.iter_rules()
                         if r.endpoint not in listed and r.endpoint not in PUBLIC)
        self.assertEqual(missing, [], "add these routes to GET_TABLE / POST_TABLE in test_access_matrix.py")

    # ---------------------------------------------------------------- pages
    def test_pages_for_every_login(self):
        problems = []
        anon = self.app.test_client()
        for template, allowed, ok_code in GET_TABLE:
            url = self.url(template)
            r = anon.get(url)
            if url.startswith("/api/"):
                if r.status_code != 401:          # background calls get "session expired", not a page
                    problems.append(f"no login  {url}: expected 401, got {r.status_code}")
            elif r.status_code != 302 or "/login" not in r.headers.get("Location", ""):
                problems.append(f"no login  {url}: {r.status_code}")
            for code in LOGINS:
                expected = ok_code if code in allowed else 403
                got = self.clients[code].get(url).status_code
                if got != expected:
                    problems.append(f"{code:5s} {url}: expected {expected}, got {got}")
        self.assertEqual(problems, [])

    def test_public_pages(self):
        anon = self.app.test_client()
        self.assertEqual(anon.get("/login").status_code, 200)
        self.assertEqual(anon.get("/forgot").status_code, 200)
        self.assertEqual(anon.get("/static/css/app.css").status_code, 200)
        for url in ("/signup", "/language?lang=hi", "/logout"):
            self.assertEqual(anon.get(url).status_code, 302, url)
        self.assertEqual(self.clients["W1"].get("/login").status_code, 302)          # already logged in

    # ---------------------------------------------------------------- changes that are not allowed
    def test_refused_changes_change_nothing(self):
        before = self.snapshot()
        problems = []
        anon = self.app.test_client()
        for template, data, allowed in POST_TABLE:
            url = self.url(template)
            form = {k: self.url(v) for k, v in data.items()}
            r = anon.post(url, data=form)
            if r.status_code != 302 or "/login" not in r.headers.get("Location", ""):
                problems.append(f"no login  POST {url}: {r.status_code}")
            for code in sorted(ALL - allowed):
                got = self.clients[code].post(url, data=form).status_code
                if got != 403:
                    problems.append(f"{code:5s} POST {url}: expected 403, got {got}")
        self.assertEqual(problems, [])
        self.assertEqual(self.snapshot(), before)

    def test_hod_of_another_department_cannot_act(self):
        """E2 (Fettling HOD) is an approver, but not of the Core Shop kaizen: refused, nothing changes."""
        before = self.snapshot()
        e2 = self.clients["E2"]
        self.assertEqual(e2.post(self.url("/approvals/{sub}/approve")).status_code, 403)
        self.assertEqual(e2.post(self.url("/approvals/{sub}/return"), data={"remarks": "x"}).status_code, 403)
        e2.post("/approvals/bulk-approve", data={"ids": [str(self.ids["sub"])]})          # skipped, not an error
        self.assertEqual(e2.post(self.url("/kaizen/{sub}/edit"), data={"action": "approve"}).status_code, 403)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
