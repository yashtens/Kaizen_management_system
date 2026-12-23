# -*- coding: utf-8 -*-
"""
Two-step approval: HOD (department super) first, then Admin / Kaizen coordinator.

    Submitted --HOD approves--> (still Submitted, waiting for Admin) --Admin approves--> Approved
    Return at any step -> Returned; on resubmit it starts again at the HOD.
    Department without an HOD -> waits for Admin, who may approve it straight away.
    Otherwise Admin can NOT approve before the HOD: the button is locked until the HOD approves.
    Supervisor, HOD and Admin have a login, and only Admin (or the coordinator: Supervisor / HOD) creates it - no self sign-up.
    A HOD entering a kaizen for the own department does the HOD step at once: it goes straight to Admin.

Run:  venv\\Scripts\\python -m unittest discover -s tests -v
"""
import json
import unittest

import test_smoke


class WorkflowTest(test_smoke.PortalTest):

    def submit(self, code="E1", **over):
        c = self.client_for(code)
        c.post("/kaizen/new", data=self.form(action="submit", **over))
        return c, self.last_id()

    def last_id(self):
        conn = self.db()
        try:
            return conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        finally:
            conn.close()

    def row(self, kid):
        conn = self.db()
        try:
            return conn.execute("SELECT * FROM kaizens WHERE id = ?", (kid,)).fetchone()
        finally:
            conn.close()

    def queue(self, code):
        return self.client_for(code).get("/approvals/").get_data(as_text=True)

    # ------------------------------------------------------------------ the happy path
    def test_hod_then_admin(self):
        emp, kid = self.submit(part_machine="Chain step one")
        self.assertIn("Waiting for HOD", emp.get(f"/kaizen/{kid}").get_data(as_text=True))
        self.assertIn("Chain step one", self.queue("H1"))

        # Step 1: HOD
        hod = self.client_for("H1")
        r = hod.post(f"/approvals/{kid}/approve", data={"remarks": "Good"}, follow_redirects=True)
        self.assertIn("sent to Admin for final approval", r.get_data(as_text=True))
        k = self.row(kid)
        self.assertEqual(k["status"], "Submitted")
        self.assertTrue(k["hod_approved_at"])
        self.assertNotIn("Chain step one", self.queue("H1"))            # no longer the HOD's job
        page = emp.get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn("HOD approved", page)
        self.assertIn("Waiting for Admin", page)
        self.assertEqual(emp.get(f"/kaizen/{kid}/edit").status_code, 403)   # owner can no longer change it

        # Step 2: coordinator (final)
        q = self.queue("C1")
        self.assertIn("Chain step one", q)
        self.assertIn("Final approve", q)
        self.assertEqual(self.client_for("C1").post(f"/approvals/{kid}/approve").status_code, 302)
        k = self.row(kid)
        self.assertEqual(k["status"], "Approved")
        self.assertTrue(k["kaizen_no"])
        conn = self.db()
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE entity = 'kaizen' AND entity_id = ? "
                                              "ORDER BY id", (str(kid),))]
        conn.close()
        self.assertEqual(actions[-2:], ["hod_approve", "approve"])

    def test_pending_badge_counts_only_my_step(self):
        self.submit()
        h1 = self.client_for("H1").get("/").get_data(as_text=True)
        self.assertIn("Approvals: 1 waiting", h1)
        self.assertNotIn("Approvals: 1 waiting", self.client_for("C1").get("/").get_data(as_text=True))
        kid = self.last_id()
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        self.assertIn("Approvals: 1 waiting", self.client_for("C1").get("/").get_data(as_text=True))

    # ------------------------------------------------------------------ returning
    def test_hod_return_and_resubmit_starts_again_at_hod(self):
        emp, kid = self.submit()
        hod = self.client_for("H1")
        hod.post(f"/approvals/{kid}/return", data={"remarks": "Add photo"})
        self.assertEqual(self.row(kid)["status"], "Returned")
        emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", benefit="With photo now"))
        k = self.row(kid)
        self.assertEqual(k["status"], "Submitted")
        self.assertIsNone(k["hod_approved_at"])

    def test_admin_return_clears_the_hod_step(self):
        emp, kid = self.submit(part_machine="Returned by admin")
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        # the HOD can no longer return it: it is Admin's turn
        self.assertEqual(self.client_for("H1").post(f"/approvals/{kid}/return",
                                                    data={"remarks": "x"}).status_code, 403)
        self.client_for("C1").post(f"/approvals/{kid}/return", data={"remarks": "Cost missing"})
        k = self.row(kid)
        self.assertEqual(k["status"], "Returned")
        self.assertIsNone(k["hod_approved_at"])
        emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", part_machine="Returned by admin"))
        self.assertIn("Returned by admin", self.queue("H1"))                # back with the HOD

    # ------------------------------------------------------------------ Admin on behalf of the HOD
    def test_department_without_hod_waits_for_admin(self):
        conn = self.db()
        no_hod = conn.execute("INSERT INTO cells(name) VALUES ('Paint Shop')").lastrowid   # no HOD here
        conn.commit()
        conn.close()
        _emp, kid = self.submit("E1", cell_id=no_hod, part_machine="No hod part")
        q = self.queue("C1")
        self.assertIn("No hod part", q.split('id="tabHod"')[0])            # main list, not the HOD tab
        self.assertIn("No HOD in this department", q)
        self.client_for("C1").post(f"/approvals/{kid}/approve")
        self.assertEqual(self.row(kid)["status"], "Approved")
        conn = self.db()
        details = conn.execute("SELECT details FROM audit_log WHERE action = 'approve' AND entity_id = ?",
                               (str(kid),)).fetchone()[0]
        conn.close()
        self.assertTrue(json.loads(details)["on_behalf_of_hod"])

    # ------------------------------------------------------------------ Admin waits for the HOD (2026-12-23)
    def test_admin_cannot_approve_before_the_hod(self):
        _emp, kid = self.submit(part_machine="Early admin")
        for code in ("admin", "C1"):                                       # Admin and old coordinator alike
            q = self.queue(code)
            hod_tab = q.split('id="tabHod"')[1]
            self.assertIn("Early admin", hod_tab)                          # shown under "Waiting for HOD"
            self.assertNotIn("Early admin", q.split('id="tabHod"')[0])     # not in the final-approval list
            self.assertRegex(hod_tab, r'class="btn btn-success approve-locked" disabled')
            self.assertNotIn(f"/approvals/{kid}/approve", q)               # no working Approve anywhere
            self.assertIn("Approve unlocks after the HOD of Core Shop approves this kaizen.", hod_tab)
        admin = self.client_for("admin")
        # Kaizen page: locked button, Return still there
        page = admin.get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn("approve-locked", page)
        self.assertNotIn(f"/approvals/{kid}/approve", page)
        self.assertIn(f"/approvals/{kid}/return", page)
        # Edit form: no Save & Approve that works
        form = admin.get(f"/kaizen/{kid}/edit").get_data(as_text=True)
        self.assertIn("approve-locked", form)
        self.assertNotIn('name="action" value="approve"', form)
        k = self.row(kid)
        r = admin.post(f"/kaizen/{kid}/edit", data=self.form(action="approve", row_version=k["row_version"]))
        self.assertEqual(r.status_code, 403)
        # Direct request and bulk approve are refused too
        r = admin.post(f"/approvals/{kid}/approve", follow_redirects=True)
        self.assertIn("still waiting for the HOD", r.get_data(as_text=True))
        admin.post("/approvals/bulk-approve", data={"ids": [str(kid)]})
        self.client_for("C1").post(f"/approvals/{kid}/approve")
        k = self.row(kid)
        self.assertEqual(k["status"], "Submitted")
        self.assertIsNone(k["approved_at"])

        # HOD approves -> green tick for Admin, Approve unlocked, final approval works
        self.client_for("H1").post(f"/approvals/{kid}/approve")   # H1 = HOD of Core Shop
        q = self.queue("admin")
        main = q.split('id="tabHod"')[0]
        self.assertIn("Early admin", main)
        self.assertIn('class="hod-tick"', main)
        self.assertIn(f"/approvals/{kid}/approve", main)
        self.assertNotIn("approve-locked", main)
        page = admin.get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn("ready for your final approval", page)
        self.assertNotIn("approve-locked", page)
        admin.post(f"/approvals/{kid}/approve")
        self.assertEqual(self.row(kid)["status"], "Approved")

    def test_admin_may_still_return_before_the_hod(self):
        _emp, kid = self.submit(part_machine="Return early")
        r = self.client_for("admin").post(f"/approvals/{kid}/return", data={"remarks": "Wrong part"})
        self.assertEqual(r.status_code, 302)
        k = self.row(kid)
        self.assertEqual(k["status"], "Returned")
        # A returned kaizen cannot be approved by Admin from the edit form either: it goes back to the HOD
        form = self.client_for("admin").get(f"/kaizen/{kid}/edit").get_data(as_text=True)
        self.assertNotIn('name="action" value="approve"', form)

    def test_database_guard_stops_admin_before_hod(self):
        """Even if the page check were passed (old page, two clicks at once), the UPDATE itself refuses."""
        from unittest import mock
        _emp, kid = self.submit(part_machine="Guard test")
        with mock.patch("kaizen.views.approvals.approve_locked", return_value=False), \
             mock.patch("kaizen.views.approvals.can_approve", return_value=True):
            self.client_for("admin").post(f"/approvals/{kid}/approve")
        self.assertEqual(self.row(kid)["status"], "Submitted")

    def test_hod_edit_and_approve_is_step_one_only(self):
        _emp, kid = self.submit()
        k = self.row(kid)
        r = self.client_for("H1").post(f"/kaizen/{kid}/edit", data=self.form(action="approve", benefit="HOD fixed",
                                                                              row_version=k["row_version"]),
                                       follow_redirects=True)
        self.assertIn("sent to Admin for final approval", r.get_data(as_text=True))
        k = self.row(kid)
        self.assertEqual((k["status"], k["benefit"]), ("Submitted", "HOD fixed"))
        self.assertTrue(k["hod_approved_at"])

    def test_bulk_approve_by_hod_sends_to_admin(self):
        _e, a = self.submit(part_machine="Bulk A")
        _e, b = self.submit(part_machine="Bulk B")
        r = self.client_for("H1").post("/approvals/bulk-approve", data={"ids": [str(a), str(b)]}, follow_redirects=True)
        self.assertIn("2 kaizen(s) approved and sent to Admin", r.get_data(as_text=True))
        self.assertTrue(all(self.row(i)["status"] == "Submitted" and self.row(i)["hod_approved_at"] for i in (a, b)))
        self.client_for("C1").post("/approvals/bulk-approve", data={"ids": [str(a), str(b)]})
        self.assertTrue(all(self.row(i)["status"] == "Approved" for i in (a, b)))

    # ------------------------------------------------------------------ logins: only Admin gives them
    def test_admin_gives_a_hod_login_that_works_at_once(self):
        conn = self.db()
        machining = conn.execute("INSERT INTO cells(name) VALUES ('New Line 9')").lastrowid
        conn.commit()
        conn.close()
        r = self.client_for("admin").post("/settings/users/new", data={
            "emp_code": "HS1", "name": "new hod", "role": "hod", "cell_id": machining, "password": "secret123"})
        self.assertEqual(r.status_code, 302)
        conn = self.db()
        u = conn.execute("SELECT role, cell_id, active FROM users WHERE emp_code = 'HS1'").fetchone()
        conn.execute("UPDATE users SET must_change_password = 0 WHERE emp_code = 'HS1'")   # skip first-login step
        conn.commit()
        conn.close()
        self.assertEqual((u["role"], u["cell_id"], u["active"]), ("hod", machining, 1))
        # can log in and approve step 1 for the own department only
        _e, kid = self.submit("E1", cell_id=machining, part_machine="Machining part")
        new_hod = self.app.test_client()
        self.assertEqual(new_hod.post("/login", data={"emp_code": "HS1", "password": "secret123"}).status_code, 302)
        self.assertIn("Machining part", new_hod.get("/approvals/").get_data(as_text=True))
        new_hod.post(f"/approvals/{kid}/approve")
        self.assertTrue(self.row(kid)["hod_approved_at"])
        _e, core = self.submit("E1")
        self.assertEqual(new_hod.post(f"/approvals/{core}/approve").status_code, 403)    # other department
        self.assertEqual(new_hod.get("/settings/").status_code, 403)                     # no plant-wide control

    def test_admin_can_take_a_login_away(self):
        admin = self.client_for("admin")
        conn = self.db()
        e2 = conn.execute("SELECT id FROM users WHERE emp_code = 'E2'").fetchone()[0]
        conn.close()
        page = admin.get(f"/settings/users/{e2}").get_data(as_text=True)
        self.assertIn('name="active"', page)
        conn = self.db()
        conn.execute("UPDATE users SET active = 0 WHERE id = ?", (e2,))
        conn.commit()
        conn.close()
        r = self.app.test_client().post("/login", data={"emp_code": "E2", "password": "pass123"})
        self.assertNotEqual(r.status_code, 302)                             # a deactivated login cannot enter

    # ------------------------------------------------- HOD fills for workers
    def test_hod_enters_kaizen_for_a_worker(self):
        _e, kid = self.submit(part_machine="Worker idea", implemented_by="Sunil Jadhav")
        k = self.row(kid)
        self.assertEqual(k["implemented_by"], "Sunil Jadhav")               # the worker gets the credit
        page = self.client_for("H1").get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn("Sunil Jadhav", page)
        self.assertIn("Entered by", page)                                   # and the HOD who typed it is shown
        # the worker's name is compulsory
        r = self.client_for("E1").post("/kaizen/new", data=self.form(action="submit", implemented_by=""))
        self.assertIn("Please write the name of the employee who did the kaizen.", r.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
