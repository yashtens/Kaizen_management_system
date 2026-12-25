# -*- coding: utf-8 -*-
"""
Fixes from the independent security / data review of 2026-12-23. Every test here failed before the fix.

  1. Import: Confirm clicked twice (or in two tabs) imports the file only once.
  2. Login: wrong passwords sent at the same moment cannot get more than 5 guesses; Change password counts too.
  3. Sessions: a password change or reset logs out the other browsers; the X-Background header no longer
     skips the forced password change.
  4. Supervisor import links "Implemented by" only to the Supervisor and their own Employee logins.
  5. Approve / Return / Bulk approve act only on the version the approver saw (not on newer, unseen edits).
  6. Bulk user import follows the rules of the Logins page.
  7. "Implemented by" suggestions: no names from other people's drafts or other departments.
  8. A Supervisor's import adds nothing to the Parts / Machines list.
  9. One waiting correction request per kaizen, also when the button is clicked many times at once.
 10. An owner can delete a kaizen only while it is still a draft.
 11. Forgot password: one waiting request per real login; unknown codes save nothing.

All names and data are made up.
"""
import io
import os
import re
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

from openpyxl import Workbook
from werkzeug.security import generate_password_hash

import test_smoke
from kaizen import create_app

HEAD = ["Sr. No.", "Cell Name", "Part Name/\nMachine Name", "P/Q/C/D/S/M", "Pillar Name", "Kaizen Theme",
        "Kaizen Idea", "Before Status", "After Status", "Benefit", "Kaizen Implementation date", "Implemented By",
        "HD Applicability", "HD Implementation status", "MP worthy", "MP Date", "MP forwarded to DM"]


def register_file(rows):
    """An Excel register like the plant's own (2 title rows, headings in row 3)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Kaizen all department"
    ws.append(["AFPL"])
    ws.append(["Kaizen monitoring"])
    ws.append(HEAD)
    for i, (cell, part, idea, who) in enumerate(rows, start=1):
        ws.append([i, cell, part, "P", "JH", "Productivity", idea, "before", "after", "benefit",
                   datetime(2025, 5, 1 + i % 28), who, 0, 0, "No", None, None])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def users_file(rows):
    wb = Workbook()
    ws = wb.active
    ws.append(["Emp Code", "Name", "Department", "Role", "Download"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def in_threads(n, fn):
    """Run fn(i) in n threads at the same moment."""
    start = threading.Barrier(n)

    def run(i):
        start.wait()
        fn(i)
    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


class HardeningTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        ids = {}
        for code, name, cell in [("S1", "Core Supervisor", self.cell), ("S2", "Fettling Supervisor", self.other_cell)]:
            ids[code] = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                                     "must_change_password) VALUES (?, ?, ?, 'employee', ?, 1, 0)",
                                     (code, name, pw, cell)).lastrowid
        for code, name, cell, sup in [("W1", "Core Worker", self.cell, "S1"), ("W2", "Fett Worker", self.other_cell, "S2")]:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, supervisor_id, "
                         "must_change_password) VALUES (?, ?, ?, 'worker', ?, ?, 0)", (code, name, pw, cell, ids[sup]))
        conn.commit()
        conn.close()

    # ---------------------------------------------------------------- helpers
    def one(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()

    def run_sql(self, sql, args=()):
        conn = self.db()
        conn.execute(sql, args)
        conn.commit()
        conn.close()

    def uid(self, code):
        return self.one("SELECT id FROM users WHERE emp_code = ?", (code,))[0]

    def count(self, sql, args=()):
        return self.one(sql, args)[0]

    def upload(self, client, rows):
        r = client.post("/import/check", data={"file": (register_file(rows), "register.xlsx"), "mode": "add"},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        return re.search(r'name="token" value="([0-9a-f]{16})"', r.get_data(as_text=True)).group(1), r

    def submit(self, client, **over):
        r = client.post("/kaizen/new", data=self.form(action="submit", **over))
        self.assertEqual(r.status_code, 302)
        return self.one("SELECT id, row_version FROM kaizens ORDER BY id DESC")

    # ---------------------------------------------------------------- 1. import twice
    def test_import_confirm_clicked_twice_imports_once(self):
        admin = self.client_for("admin")
        token, _r = self.upload(admin, [("Core Shop", f"Part {i}", f"Idea {i}", "Somebody") for i in range(30)])
        lock = os.path.join(os.path.dirname(self.app.config["UPLOAD_FOLDER"]), "imports", f"{token}.lock")
        open(lock, "w").close()                                   # the first click is still busy
        r = admin.post("/import/confirm", data={"token": token}, follow_redirects=True)
        self.assertIn("being imported already", r.get_data(as_text=True))
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens"), 0)
        os.remove(lock)
        self.assertEqual(admin.post("/import/confirm", data={"token": token}).status_code, 200)
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens"), 30)
        r = admin.post("/import/confirm", data={"token": token}, follow_redirects=True)
        self.assertIn("already been imported", r.get_data(as_text=True))
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens"), 30)

        # two clicks at the same moment on a bigger file (this imported every row twice before)
        token, _r = self.upload(admin, [("Core Shop", f"Big {i}", f"Big idea {i}", "Somebody") for i in range(400)])
        clients = [self.client_for("admin"), self.client_for("admin")]
        in_threads(2, lambda i: clients[i].post("/import/confirm", data={"token": token}))
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens"), 430)

    # ---------------------------------------------------------------- 2. login attempts
    def test_parallel_wrong_passwords_get_only_five_guesses(self):
        checked = []

        def guess(i):
            body = self.app.test_client().post("/login", data={"emp_code": "H1", "password": f"guess{i}"}) \
                .get_data(as_text=True)
            if "Wrong employee code or password" in body:
                checked.append(i)                     # this password was really compared
        for _round in range(3):
            in_threads(8, guess)
        self.assertLessEqual(len(checked), 5, "more than 5 passwords were tried")
        self.assertGreater(self.one("SELECT locked_until FROM users WHERE emp_code = 'H1'")[0],
                           datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        r = self.app.test_client().post("/login", data={"emp_code": "H1", "password": "pass123"})
        self.assertEqual(r.status_code, 200)          # locked: even the right password waits
        self.assertIn("Too many wrong attempts", r.get_data(as_text=True))

    def test_right_password_on_the_last_attempt_still_logs_in(self):
        anon = self.app.test_client()
        for i in range(4):
            anon.post("/login", data={"emp_code": "H1", "password": f"bad{i}"})
        self.assertEqual(anon.post("/login", data={"emp_code": "H1", "password": "pass123"}).status_code, 302)
        self.assertEqual(tuple(self.one("SELECT failed_logins, locked_until FROM users WHERE emp_code = 'H1'")),
                         (0, None))

    def test_counting_starts_again_after_the_lock_ran_out(self):
        past = (datetime.now() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
        self.run_sql("UPDATE users SET failed_logins = 5, locked_until = ? WHERE emp_code = 'H1'", (past,))
        anon = self.app.test_client()
        r = anon.post("/login", data={"emp_code": "H1", "password": "bad"})
        self.assertIn("Wrong employee code or password", r.get_data(as_text=True))
        self.assertEqual(tuple(self.one("SELECT failed_logins, locked_until FROM users WHERE emp_code = 'H1'")),
                         (1, None))
        for i in range(4):
            anon.post("/login", data={"emp_code": "H1", "password": f"bad{i}"})
        self.assertIsNotNone(self.one("SELECT locked_until FROM users WHERE emp_code = 'H1'")[0])

    def test_change_password_cannot_be_used_to_guess(self):
        h1 = self.client_for("H1")
        wrong = {"current_password": "nope", "new_password": "brandnew1", "confirm_password": "brandnew1"}
        for _i in range(4):
            r = h1.post("/change-password", data=wrong)
            self.assertIn("Current password is wrong", r.get_data(as_text=True))
        r = h1.post("/change-password", data=wrong, follow_redirects=True)
        self.assertIn("Too many wrong attempts", r.get_data(as_text=True))
        self.assertEqual(h1.get("/approvals/").status_code, 302)              # logged out
        self.assertEqual(self.app.test_client().post(
            "/login", data={"emp_code": "H1", "password": "pass123"}).status_code, 200)   # locked
        # a right current password clears the count
        self.run_sql("UPDATE users SET failed_logins = 3, locked_until = NULL WHERE emp_code = 'H1'")
        r = self.client_for("H1").post("/change-password", data={"current_password": "pass123",
                                                                 "new_password": "x", "confirm_password": "x"})
        self.assertIn("at least", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT failed_logins FROM users WHERE emp_code = 'H1'")[0], 0)

    # ---------------------------------------------------------------- 3. sessions
    def test_password_change_logs_out_the_other_browsers(self):
        here, there = self.client_for("H1"), self.client_for("H1")
        r = here.post("/change-password", data={"current_password": "pass123", "new_password": "brandnew1",
                                                "confirm_password": "brandnew1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(here.get("/approvals/").status_code, 200)            # this browser stays logged in
        r = there.get("/approvals/", follow_redirects=True)
        self.assertIn("Your password was changed", r.get_data(as_text=True))
        self.assertEqual(there.get("/approvals/").status_code, 302)

    def test_password_reset_by_supervisor_or_admin_logs_the_user_out(self):
        thief = self.client_for("W1")                       # someone who learned W1's password
        self.assertEqual(thief.get("/my").status_code, 200)
        self.assertEqual(self.client_for("S1").post(f"/team/{self.uid('W1')}",
                                                    data={"op": "reset", "new_password": "newpass9"}).status_code, 302)
        r = thief.get("/my")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])     # logged out - not just sent to Change password

        h1 = self.client_for("H1")
        self.client_for("admin").post(f"/settings/users/{self.uid('H1')}", data={"op": "reset",
                                                                                "new_password": "temp1234"})
        self.assertIn("/login", h1.get("/approvals/").headers["Location"])

    def test_background_header_does_not_skip_the_forced_password_change(self):
        w1 = self.client_for("W1")
        self.run_sql("UPDATE users SET must_change_password = 1 WHERE emp_code = 'W1'")
        bg = {"X-Background": "1"}
        self.assertEqual(w1.get("/my", headers=bg).status_code, 401)
        r = w1.post("/kaizen/new", data=self.form(action="submit", idea="sent around the password change"),
                    headers=bg)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens"), 0)
        self.assertEqual(self.client_for("H1").get("/dashboard/data").status_code, 200)
        self.assertIn("/change-password", w1.get("/my").headers["Location"])
        self.assertEqual(w1.get("/change-password").status_code, 200)

    def test_browsers_logged_in_before_the_upgrade_stay_logged_in(self):
        c = self.client_for("H1")
        with c.session_transaction() as s:
            s.pop("sv")                                     # a login made by the old version
        self.assertEqual(c.get("/approvals/").status_code, 200)

    # ---------------------------------------------------------------- 4 + 8. Supervisor import
    def test_supervisor_import_links_only_own_employees_and_adds_no_parts(self):
        self.machine("Cylinder head HPDC-3", self.cell)
        machines_before = self.count("SELECT COUNT(*) FROM machines")
        s1 = self.client_for("S1")
        token, r = self.upload(s1, [("Core Shop", "Cylinder head HPDC-3", "Idea by own employee", "Core Worker"),
                                    ("Core Shop", "Junk part 1", "Idea by Fettling employee", "Fett Worker"),
                                    ("Core Shop", "Junk part 2", "Idea by the HOD", "Core Hod"),
                                    ("", "Junk part 3", "Idea by the supervisor", "S1")])
        page = r.get_data(as_text=True)
        self.assertIn("Not one of your Employee logins", page)
        self.assertIn("Not in the Parts / Machines list", page)
        s1.post("/import/confirm", data={"token": token})
        owner = {row[0]: row[1] for row in self.db().execute(
            "SELECT k.idea, u.emp_code FROM kaizens k LEFT JOIN users u ON u.id = k.owner_id")}
        self.assertEqual(owner, {"Idea by own employee": "W1", "Idea by Fettling employee": None,
                                 "Idea by the HOD": None, "Idea by the supervisor": "S1"})
        fett_id = self.one("SELECT id FROM kaizens WHERE idea = 'Idea by Fettling employee'")[0]
        w2 = self.client_for("W2")
        self.assertEqual(w2.get(f"/kaizen/{fett_id}").status_code, 403)
        self.assertNotIn("Idea by Fettling employee", w2.get("/my").get_data(as_text=True))

        # nothing added to the list; a known name is linked, a new one stays as typed
        self.assertEqual(self.count("SELECT COUNT(*) FROM machines"), machines_before)
        linked = dict(self.db().execute("SELECT part_machine, machine_id IS NOT NULL FROM kaizens").fetchall())
        self.assertEqual(linked, {"Cylinder head HPDC-3": 1, "Junk part 1": 0, "Junk part 2": 0, "Junk part 3": 0})
        # also not when the portal starts again; once approved, the name joins the list
        create_app(self.app.config)
        self.assertEqual(self.count("SELECT COUNT(*) FROM machines"), machines_before)
        self.run_sql("UPDATE kaizens SET status = 'Approved' WHERE part_machine = 'Junk part 1'")
        create_app(self.app.config)
        self.assertEqual(self.count("SELECT COUNT(*) FROM machines WHERE name = 'Junk part 1'"), 1)

    def test_admin_import_still_adds_new_parts(self):
        admin = self.client_for("admin")
        token, _r = self.upload(admin, [("Core Shop", "Brand new part", "Imported idea", "Somebody")])
        admin.post("/import/confirm", data={"token": token})
        self.assertEqual(self.count("SELECT COUNT(*) FROM machines WHERE name = 'Brand new part'"), 1)
        self.assertIsNotNone(self.one("SELECT machine_id FROM kaizens WHERE idea = 'Imported idea'")[0])

    # ---------------------------------------------------------------- 5. approve what was seen
    def test_approve_acts_only_on_the_version_seen(self):
        s1, h1 = self.client_for("S1"), self.client_for("H1")
        kid, seen = self.submit(s1, idea="small idea", cost_saved="5000")
        page = h1.get("/approvals/").get_data(as_text=True)
        self.assertIn(f'name="rv" value="{seen}"', page)
        self.assertIn(f'name="rv_{kid}" value="{seen}"', page)
        self.assertIn(f'name="rv" value="{seen}"', h1.get(f"/kaizen/{kid}").get_data(as_text=True))
        # the owner changes the content while the HOD still has the old page open
        r = s1.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", idea="totally different idea",
                                                          cost_saved="99999999", row_version=seen))
        self.assertEqual(r.status_code, 302)
        r = h1.post(f"/approvals/{kid}/approve", data={"rv": seen}, follow_redirects=True)
        self.assertIn("was changed after you opened it", r.get_data(as_text=True))
        self.assertIsNone(self.one("SELECT hod_approved_at FROM kaizens WHERE id = ?", (kid,))[0])
        r = h1.post(f"/approvals/{kid}/return", data={"rv": seen, "remarks": "old remarks"}, follow_redirects=True)
        self.assertIn("was changed after you opened it", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT status FROM kaizens WHERE id = ?", (kid,))[0], "Submitted")
        # with the page opened again (new version) it works
        now_v = self.one("SELECT row_version FROM kaizens WHERE id = ?", (kid,))[0]
        h1.post(f"/approvals/{kid}/approve", data={"rv": now_v})
        self.assertIsNotNone(self.one("SELECT hod_approved_at FROM kaizens WHERE id = ?", (kid,))[0])

    def test_bulk_approve_skips_kaizens_changed_meanwhile(self):
        s1, h1 = self.client_for("S1"), self.client_for("H1")
        a, a_v = self.submit(s1, idea="first idea")
        b, b_v = self.submit(s1, idea="second idea", part_machine="Core box 7")
        s1.post(f"/kaizen/{b}/edit", data=self.form(action="submit", idea="second idea changed",
                                                    part_machine="Core box 7", row_version=b_v))
        r = h1.post("/approvals/bulk-approve", data={"ids": [a, b], f"rv_{a}": a_v, f"rv_{b}": b_v},
                    follow_redirects=True)
        self.assertIn("were changed after you opened this page", r.get_data(as_text=True))
        approved = dict(self.db().execute("SELECT id, hod_approved_at IS NOT NULL FROM kaizens").fetchall())
        self.assertEqual(approved, {a: 1, b: 0})

    def test_approve_without_version_still_works(self):
        kid, _v = self.submit(self.client_for("S1"))
        self.client_for("H1").post(f"/approvals/{kid}/approve", data={})
        self.assertIsNotNone(self.one("SELECT hod_approved_at FROM kaizens WHERE id = ?", (kid,))[0])

    # ---------------------------------------------------------------- 6. bulk user import
    def test_bulk_user_import_follows_the_logins_rules(self):
        admin, coord = self.client_for("admin"), self.client_for("C1")
        r = admin.post("/settings/users/import", content_type="multipart/form-data",
                       data={"file": (users_file([["admin", "Administrator", "Quality", "HOD", ""]]), "u.xlsx"),
                             "initial_password": "abcdef"})
        self.assertIn("you cannot change your own role", r.get_data(as_text=True))
        self.assertEqual(self.count("SELECT COUNT(*) FROM users WHERE role = 'admin' AND active = 1"), 1)

        r = coord.post("/settings/users/import", content_type="multipart/form-data",
                       data={"file": (users_file([["S1", "Core Supervisor", "Fettling", "HOD", ""]]), "u.xlsx"),
                             "initial_password": "abcdef"})
        self.assertIn("still has 1 employee login", r.get_data(as_text=True))
        self.assertEqual(self.one("SELECT role FROM users WHERE emp_code = 'S1'")[0], "employee")

        admin.post("/settings/users/import", content_type="multipart/form-data",
                   data={"file": (users_file([["S1", "Core Supervisor", "Fettling", "Supervisor", ""]]), "u.xlsx"),
                         "initial_password": "abcdef"})
        self.assertEqual(self.one("SELECT cell_id FROM users WHERE emp_code = 'S1'")[0], self.other_cell)
        self.assertEqual(self.one("SELECT cell_id FROM users WHERE emp_code = 'W1'")[0], self.other_cell)

    # ---------------------------------------------------------------- 7. name suggestions
    def test_name_suggestions_hide_drafts_and_other_departments(self):
        fett_part = self.machine("Fettling grinder", self.other_cell)
        r = self.client_for("W2").post("/kaizen/new", data=self.form(
            action="draft", cell_id=self.other_cell, machine_id=fett_part, implemented_by="Secret Draftperson"))
        self.assertEqual(r.status_code, 302)
        conn = self.db()
        conn.execute("INSERT INTO kaizens(status, cell_id, idea, implemented_by, impl_date, month_key) "
                     "VALUES ('Approved', ?, 'x', 'Fettling Approved Person', '2026-11-02', '2026-11')",
                     (self.other_cell,))
        conn.commit()
        conn.close()
        for code in ("W1", "S1", "H1", "admin"):
            self.assertNotIn("Secret Draftperson", self.client_for(code).get("/kaizen/new").get_data(as_text=True),
                             code)
        self.assertIn("Secret Draftperson", self.client_for("W2").get("/kaizen/new").get_data(as_text=True))
        self.assertNotIn("Fettling Approved Person", self.client_for("H1").get("/kaizen/new").get_data(as_text=True))
        self.assertIn("Fettling Approved Person", self.client_for("S2").get("/kaizen/new").get_data(as_text=True))
        self.assertIn("Fettling Approved Person", self.client_for("admin").get("/kaizen/new").get_data(as_text=True))

    # ---------------------------------------------------------------- 9. correction requests
    def test_one_waiting_correction_request_even_with_many_clicks(self):
        s1 = self.uid("S1")
        conn = self.db()
        kid = conn.execute("INSERT INTO kaizens(kaizen_no, status, cell_id, owner_id, created_by, idea) "
                           "VALUES ('KZ-2627-0001', 'Approved', ?, ?, ?, 'approved idea')",
                           (self.cell, s1, s1)).lastrowid
        conn.commit()
        conn.close()
        clients = [self.client_for("S1") for _ in range(6)]
        in_threads(6, lambda i: clients[i].post(f"/kaizen/{kid}/correction",
                                                data={"request_text": "please correct the cost"}))
        self.assertEqual(self.count("SELECT COUNT(*) FROM correction_requests WHERE kaizen_id = ? "
                                    "AND status = 'Pending'", (kid,)), 1)

    def test_upgrade_closes_old_double_requests(self):
        s1 = self.uid("S1")
        conn = self.db()
        kid = conn.execute("INSERT INTO kaizens(status, cell_id, owner_id, idea) VALUES ('Approved', ?, ?, 'x')",
                           (self.cell, s1)).lastrowid
        conn.execute("DROP INDEX ux_cr_one_pending")         # a database from before the fix
        for _i in range(3):
            conn.execute("INSERT INTO correction_requests(kaizen_id, requested_by, request_text) VALUES (?, ?, 'fix')",
                         (kid, s1))
        conn.commit()
        conn.close()
        create_app(self.app.config)
        self.assertEqual(self.count("SELECT COUNT(*) FROM correction_requests WHERE status = 'Pending'"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM correction_requests WHERE status = 'Rejected'"), 2)
        self.assertEqual(self.count("SELECT COUNT(*) FROM sqlite_master WHERE name = 'ux_cr_one_pending'"), 1)

    # ---------------------------------------------------------------- 10. delete only a draft
    def test_owner_deletes_only_a_draft(self):
        s1 = self.client_for("S1")
        s1.post("/kaizen/new", data=self.form(action="draft"))
        kid = self.one("SELECT id FROM kaizens WHERE status = 'Draft'")[0]
        # submitted in another tab just after this delete was checked
        self.run_sql("UPDATE kaizens SET status = 'Submitted' WHERE id = ?", (kid,))
        with mock.patch("kaizen.views.kaizens.can_delete", return_value=True):
            r = s1.post(f"/kaizen/{kid}/delete", follow_redirects=True)
        self.assertIn("no longer a draft", r.get_data(as_text=True))
        self.assertEqual(self.count("SELECT COUNT(*) FROM kaizens WHERE id = ?", (kid,)), 1)

    # ---------------------------------------------------------------- 11. forgot password
    def test_forgot_password_requests_cannot_be_flooded(self):
        anon = self.app.test_client()
        answers = set()
        for code in ("E2", "E2", "e2", "NOBODY-123"):
            r = anon.post("/forgot", data={"emp_code": code, "note": "lost it"}, follow_redirects=True)
            answers.add("Your request has been sent to Admin" in r.get_data(as_text=True))
        self.assertEqual(answers, {True})                    # the same answer for every code
        self.assertEqual(self.count("SELECT COUNT(*) FROM password_requests"), 1)
        self.run_sql("UPDATE password_requests SET status = 'Done'")
        anon.post("/forgot", data={"emp_code": "E2"})
        self.assertEqual(self.count("SELECT COUNT(*) FROM password_requests WHERE status = 'Pending'"), 1)


if __name__ == "__main__":
    unittest.main()
