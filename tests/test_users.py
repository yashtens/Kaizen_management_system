# -*- coding: utf-8 -*-
"""
Settings > Users > Delete user.

Run:  venv\\Scripts\\python -m unittest discover -s tests -v
"""
import unittest

import test_smoke


class DeleteUserTest(test_smoke.PortalTest):

    def user(self, code):
        conn = self.db()
        try:
            return conn.execute("SELECT * FROM users WHERE emp_code = ?", (code,)).fetchone()
        finally:
            conn.close()

    def add_user(self, code, role="employee"):
        conn = self.db()
        uid = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, must_change_password) "
                           "VALUES (?, 'Temp Person', 'x', ?, ?, 0)", (code, role, self.cell)).lastrowid
        conn.commit()
        conn.close()
        return uid

    def test_unused_user_is_removed_completely(self):
        uid = self.add_user("T1")
        admin = self.client_for("admin")
        self.assertIn(f"/settings/users/{uid}/delete", admin.get("/settings/users").get_data(as_text=True))
        r = admin.post(f"/settings/users/{uid}/delete", follow_redirects=True)
        self.assertIn("deleted", r.get_data(as_text=True))
        self.assertIsNone(self.user("T1"))

    def test_user_with_kaizens_loses_access_but_history_stays(self):
        emp = self.client_for("E1")                       # logged in before the delete
        emp.post("/kaizen/new", data=self.form(action="submit"))
        conn = self.db()
        kid = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        conn.close()
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        self.client_for("C1").post(f"/approvals/{kid}/approve")
        hod_id = self.user("H1")["id"]

        admin = self.client_for("admin")
        r = admin.post(f"/settings/users/{hod_id}/delete", follow_redirects=True)
        self.assertIn("can no longer log in", r.get_data(as_text=True))
        self.assertIsNone(self.user("H1"))                  # code is free again ...
        conn = self.db()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (hod_id,)).fetchone()
        conn.close()
        self.assertEqual((row["active"], row["signup_status"]), (0, "Deleted"))   # ... but the name is kept
        self.assertNotIn("Core Hod", admin.get("/settings/users").get_data(as_text=True))
        self.assertIn("Core Hod", emp.get(f"/kaizen/{kid}").get_data(as_text=True))   # still on the kaizen
        # cannot log in any more
        c = self.app.test_client()
        self.assertNotEqual(c.post("/login", data={"emp_code": "H1", "password": "pass123"}).status_code, 302)
        # the same employee code can be given to a new login
        r = admin.post("/settings/users/new", data={"emp_code": "H1", "name": "New Hod", "role": "hod",
                                                     "cell_id": str(self.cell), "password": "secret123"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.user("H1")["name"], "New Hod")

    def test_logged_in_session_ends_when_deleted(self):
        emp = self.client_for("E1")
        self.assertEqual(emp.get("/my").status_code, 200)
        self.client_for("admin").post(f"/settings/users/{self.user('E1')['id']}/delete")
        self.assertEqual(emp.get("/my").status_code, 302)               # back to the login page

    def test_who_may_delete(self):
        admin_id = self.user("admin")["id"]
        # nobody deletes their own login
        r = self.client_for("admin").post(f"/settings/users/{admin_id}/delete", follow_redirects=True)
        self.assertIn("cannot delete your own login", r.get_data(as_text=True))
        self.assertIsNotNone(self.user("admin"))
        # coordinator cannot delete Admin, employees and HODs cannot delete anyone
        self.assertEqual(self.client_for("C1").post(f"/settings/users/{admin_id}/delete").status_code, 403)
        uid = self.add_user("T2")
        self.assertEqual(self.client_for("E1").post(f"/settings/users/{uid}/delete").status_code, 403)
        self.assertEqual(self.client_for("H1").post(f"/settings/users/{uid}/delete").status_code, 403)
        # coordinator may delete an employee
        self.assertEqual(self.client_for("C1").post(f"/settings/users/{uid}/delete").status_code, 302)
        self.assertIsNone(self.user("T2"))

    def test_delete_is_logged(self):
        uid = self.add_user("T3")
        self.client_for("admin").post(f"/settings/users/{uid}/delete")
        conn = self.db()
        n = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'delete' AND entity = 'user' "
                         "AND entity_id = ?", (str(uid),)).fetchone()[0]
        conn.close()
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
