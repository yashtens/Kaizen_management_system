# -*- coding: utf-8 -*-
"""Home page: Admin sees the plant's register totals till now; a HOD sees their own numbers."""
import unittest
from contextlib import closing

import test_smoke


class HomeTest(test_smoke.PortalTest):

    def test_admin_home_shows_whole_register_till_now(self):
        e1 = self.client_for("E1")
        e1.post("/kaizen/new", data=self.form(action="submit", cost_saved="1000", hd_implemented="2"))
        e1.post("/kaizen/new", data=self.form(action="submit", cost_saved="500", hd_implemented="1"))
        e1.post("/kaizen/new", data=self.form(action="submit"))                   # stays waiting
        with closing(self.db()) as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM kaizens ORDER BY id")]
            # an approved kaizen from an older financial year also counts "till now"
            conn.execute("UPDATE kaizens SET month_key = '2024-05' WHERE id = ?", (ids[1],))
            conn.commit()
        for kid in ids[:2]:
            self.client_for("H1").post(f"/approvals/{kid}/approve")
            self.client_for("admin").post(f"/approvals/{kid}/approve")

        page = self.client_for("admin").get("/").get_data(as_text=True)
        self.assertIn("Plant numbers – till now", page)
        self.assertNotIn("My numbers", page)
        self.assertIn('data-count="2"', page)                 # both approved, all years (as the Register)
        self.assertIn('data-count="1"', page)                 # one waiting
        self.assertIn('data-count="3"', page)                 # HD implemented 2 + 1
        self.assertIn("₹ 1,500", page)
        self.assertIn('href="/register?status=Submitted"', page)
        # the same total as the Register's default view
        reg = self.client_for("admin").get("/register").get_data(as_text=True)
        self.assertIn("KZ-", reg)

    def test_hod_home_keeps_own_numbers(self):
        page = self.client_for("H1").get("/").get_data(as_text=True)
        self.assertIn("My numbers", page)
        self.assertNotIn("Plant numbers – till now", page)


if __name__ == "__main__":
    unittest.main()
