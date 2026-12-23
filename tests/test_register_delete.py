# -*- coding: utf-8 -*-
"""Deleting kaizens from the Register (admin only): one row, or the ticked rows."""
import unittest
import test_smoke


class RegisterDeleteTest(test_smoke.PortalTest):

    def approved(self, idea):
        """An approved kaizen with an HD plan row (it must go with the kaizen)."""
        conn = self.db()
        kid = conn.execute(
            "INSERT INTO kaizens(cell_id, part_machine, idea, impl_date, month_key, fy, status, kaizen_no) "
            "VALUES (?, 'Part', ?, '2025-05-05', '2025-05', '2526', 'Approved', ?)",
            (self.cell, idea, f"KZ-2526-{idea[-1]}")).lastrowid
        conn.execute("INSERT INTO hd_plan(kaizen_id, equipment) VALUES (?, 'M/c 2')", (kid,))
        conn.commit()
        conn.close()
        return kid

    def ids(self):
        conn = self.db()
        try:
            return [r[0] for r in conn.execute("SELECT id FROM kaizens ORDER BY id")]
        finally:
            conn.close()

    def test_admin_sees_delete_buttons_others_do_not(self):
        kid = self.approved("Idea 1")
        html = self.client_for("admin").get("/register").get_data(as_text=True)
        self.assertIn(f'action="/kaizen/{kid}/delete"', html)
        self.assertIn('id="bulkDel"', html)
        for code in ("C1", "H1", "E1"):
            html = self.client_for(code).get("/register").get_data(as_text=True)
            self.assertNotIn("/delete", html)
            self.assertNotIn('id="bulkDel"', html)

    def test_delete_one_returns_to_register(self):
        a, b = self.approved("Idea 1"), self.approved("Idea 2")
        admin = self.client_for("admin")
        r = admin.post(f"/kaizen/{a}/delete", data={"next": "/register?fy=2526&page=1"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/register?fy=2526&page=1"))
        self.assertEqual(self.ids(), [b])
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM hd_plan WHERE kaizen_id = ?", (a,)).fetchone()[0], 0)
        self.assertTrue(conn.execute("SELECT 1 FROM audit_log WHERE action = 'delete' AND entity_id = ?",
                                     (str(a),)).fetchone())
        conn.close()
        # An outside address is never followed
        r = admin.post(f"/kaizen/{b}/delete", data={"next": "//evil.example/x"})
        self.assertTrue(r.headers["Location"].endswith("/my"))

    def test_bulk_delete(self):
        a, b, c = self.approved("Idea 1"), self.approved("Idea 2"), self.approved("Idea 3")
        admin = self.client_for("admin")
        r = admin.post("/kaizen/bulk-delete", data={"ids": [str(a), str(c), "abc", "999999"], "next": "/register"},
                       follow_redirects=True)
        self.assertIn("2 kaizens deleted", r.get_data(as_text=True))
        self.assertEqual(self.ids(), [b])
        r = admin.post("/kaizen/bulk-delete", data={}, follow_redirects=True)
        self.assertIn("Tick at least one kaizen", r.get_data(as_text=True))

    def test_others_cannot_delete(self):
        a = self.approved("Idea 1")
        for code in ("C1", "H1", "E1"):
            c = self.client_for(code)
            self.assertEqual(c.post(f"/kaizen/{a}/delete").status_code, 403)
            self.assertEqual(c.post("/kaizen/bulk-delete", data={"ids": [str(a)]}).status_code, 403)
        self.assertEqual(self.ids(), [a])


if __name__ == "__main__":
    unittest.main()
