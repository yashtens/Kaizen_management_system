# -*- coding: utf-8 -*-
"""
Two people working on the same kaizen at the same time.

Nobody's work may be silently overwritten: when someone else saved first, the
second save is refused with a clear message and nothing is changed.
"""
import unittest

import test_smoke


class ConflictTest(test_smoke.PortalTest):

    def submitted(self):
        emp = self.client_for("E1")
        emp.post("/kaizen/new", data=self.form(action="submit"))
        conn = self.db()
        k = conn.execute("SELECT id, row_version FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        return emp, k[0], k[1]

    def row(self, kid):
        conn = self.db()
        try:
            return conn.execute("SELECT * FROM kaizens WHERE id = ?", (kid,)).fetchone()
        finally:
            conn.close()

    def approve_both_steps(self, kid):
        """HOD (step 1) then coordinator (final step)."""
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        self.client_for("C1").post(f"/approvals/{kid}/approve")

    def test_second_approver_is_told_and_nothing_changes(self):
        _emp, kid, _v = self.submitted()
        hod, coord, admin = self.client_for("H1"), self.client_for("C1"), self.client_for("admin")
        self.assertEqual(hod.post(f"/approvals/{kid}/approve").status_code, 302)
        self.assertEqual(hod.post(f"/approvals/{kid}/approve").status_code, 403)   # HOD step already done
        self.assertEqual(coord.post(f"/approvals/{kid}/approve").status_code, 302)
        # Admin had the queue open and presses Approve a moment later
        r = admin.post(f"/approvals/{kid}/approve")
        self.assertEqual(r.status_code, 403)                  # already approved -> refused
        self.assertEqual(self.row(kid)["approved_by"], self.user_id("C1"))
        self.assertEqual(self.row(kid)["hod_approved_by"], self.user_id("H1"))

    def test_return_after_approval_is_refused(self):
        _emp, kid, _v = self.submitted()
        self.approve_both_steps(kid)
        r = self.client_for("C1").post(f"/approvals/{kid}/return", data={"remarks": "fix it"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.row(kid)["status"], "Approved")

    def test_every_save_counts_up_the_version(self):
        emp, kid, v0 = self.submitted()
        emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=v0, benefit="Better"))
        self.assertEqual(self.row(kid)["row_version"], v0 + 1)
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        self.assertEqual(self.row(kid)["row_version"], v0 + 2)

    def test_old_form_cannot_overwrite_newer_changes(self):
        """Employee and HOD open the edit form together; the HOD saves first."""
        emp, kid, v0 = self.submitted()
        hod = self.client_for("H1")
        hod.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=v0, benefit="HOD wording"))
        self.assertEqual(self.row(kid)["benefit"], "HOD wording")
        # The employee's form still carries the old version
        r = emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=v0, benefit="Employee wording"))
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)                  # form shown again ...
        self.assertIn("NOT saved", html)
        self.assertIn("Employee wording", html)               # ... with what the employee typed
        self.assertIn(f'name="row_version" value="{v0 + 1}"', html)   # ready to save on the new version
        self.assertEqual(self.row(kid)["benefit"], "HOD wording")     # nothing overwritten
        # Saving again from the refreshed form works
        emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=v0 + 1, benefit="Agreed"))
        self.assertEqual(self.row(kid)["benefit"], "Agreed")

    def test_employee_edit_cannot_undo_an_approval(self):
        """HOD approves while the employee still has the edit form open."""
        emp, kid, v0 = self.submitted()
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        r = emp.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", row_version=v0, benefit="Late change"))
        self.assertEqual(r.status_code, 302)                  # sent to the kaizen page with a message
        self.assertIn("NOT saved", emp.get(r.headers["Location"]).get_data(as_text=True))
        k = self.row(kid)
        self.assertEqual(k["status"], "Submitted")
        self.assertTrue(k["hod_approved_at"])                 # HOD approval kept
        self.assertNotEqual(k["benefit"], "Late change")

    def test_correction_request_rejected_once(self):
        emp, kid, _v = self.submitted()
        self.approve_both_steps(kid)
        emp.post(f"/kaizen/{kid}/correction", data={"request_text": "Wrong cost"})
        conn = self.db()
        cid = conn.execute("SELECT id FROM correction_requests WHERE kaizen_id = ?", (kid,)).fetchone()[0]
        conn.close()
        self.assertEqual(self.client_for("H1").post(f"/approvals/correction/{cid}/reject",
                                                    data={"remarks": "Cost is right"}).status_code, 302)
        self.assertEqual(self.client_for("C1").post(f"/approvals/correction/{cid}/reject",
                                                    data={"remarks": "No"}).status_code, 403)

    def user_id(self, code):
        conn = self.db()
        try:
            return conn.execute("SELECT id FROM users WHERE emp_code = ?", (code,)).fetchone()[0]
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
