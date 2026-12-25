# -*- coding: utf-8 -*-
"""
Speed changes of 2026-12-23 (measured on a made-up register of 25,000 kaizens):
  - indexes for the Register (newest first), Home "recent kaizens" and the list of years:
    the database must really use them (no sorting of the whole register for one page);
  - Admin Home totals worked out in one pass - the numbers must stay exactly the same;
  - dashboard numbers shared between screens until the data changes - never stale.
"""
import unittest

import test_smoke
from kaizen.kaizen_service import KAIZEN_SELECT


class SpeedTest(test_smoke.PortalTest):

    def add(self, n, status="Approved", month="2026-11", saved=1000.0, hd_app=2, hd_impl=1, cell=None):
        conn = self.db()
        for i in range(n):
            conn.execute("INSERT INTO kaizens(status, cell_id, idea, impl_date, month_key, fy, cost_saved, "
                         "hd_applicable, hd_implemented, submitted_at) VALUES (?, ?, 'x', ?, ?, '2627', ?, ?, ?, "
                         "datetime('now'))", (status, cell or self.cell, f"{month}-0{1 + i % 9}", month, saved,
                                               hd_app, hd_impl))
        conn.commit()
        conn.close()

    def plan(self, sql, args=()):
        conn = self.db()
        try:
            return " | ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))
        finally:
            conn.close()

    def fill_like_a_plant(self, n=3000):
        """A register of n kaizens over 3 years and several departments, plus the table statistics
        the portal makes at start-up - so the planner chooses as it does on a real, full register."""
        conn = self.db()
        cells = [r[0] for r in conn.execute("SELECT id FROM cells")] or [self.cell]
        rows = []
        for i in range(n):
            y, m = 2024 + i % 3, 1 + i % 12
            status = ("Approved", "Approved", "Approved", "Approved", "Submitted", "Returned", "Draft")[i % 7]
            rows.append((status, cells[i % len(cells)], f"{y}-{m:02d}-{1 + i % 28:02d}", f"{y}-{m:02d}",
                         f"{y % 100}{y % 100 + 1}", f"{y}-{m:02d}-{1 + i % 28:02d} 10:00:00"))
        conn.executemany("INSERT INTO kaizens(status, cell_id, idea, impl_date, month_key, fy, submitted_at, approved_at) "
                         "VALUES (?, ?, 'x', ?, ?, ?, ?, ?6)", rows)
        conn.commit()
        conn.execute("ANALYZE")
        conn.close()

    def test_lists_use_the_indexes(self):
        self.fill_like_a_plant()
        newest = " ORDER BY k.impl_date DESC NULLS LAST, k.id DESC LIMIT 25"
        p = self.plan(KAIZEN_SELECT + " WHERE k.status <> 'Draft' AND k.status = ?" + newest, ("Approved",))
        self.assertIn("ix_kz_status_impl", p)
        self.assertNotIn("TEMP B-TREE FOR ORDER BY", p)
        p = self.plan(KAIZEN_SELECT + " WHERE k.status <> 'Draft'" + newest)
        self.assertIn("ix_kz_impl", p)
        p = self.plan(KAIZEN_SELECT + " WHERE k.status <> 'Draft' ORDER BY IFNULL(k.submitted_at, k.created_at) DESC, "
                                      "k.id DESC LIMIT 8")
        self.assertIn("ix_kz_recent", p)
        self.assertNotIn("TEMP B-TREE FOR ORDER BY", p)
        self.assertIn("ix_kz_fy", self.plan("SELECT DISTINCT fy FROM kaizens WHERE fy IS NOT NULL"))
        # counts of approved kaizens per month / year / department (Home, dashboard)
        for sql, args in [("SELECT COUNT(*) FROM kaizens WHERE status = 'Approved' AND month_key = ?", ("2026-12",)),
                          ("SELECT month_key, COUNT(*) FROM kaizens WHERE status = 'Approved' AND month_key BETWEEN ? "
                           "AND ? AND cell_id = ? GROUP BY month_key", ("2026-04", "2027-03", self.cell))]:
            self.assertIn("ix_kz_status_month", self.plan(sql, args))
        # Home of HOD / Supervisor: the 6 latest approved kaizens, read straight from the index (no sort of all)
        plan = self.plan("SELECT id FROM kaizens k WHERE k.status = 'Approved' "
                         "ORDER BY IFNULL(k.approved_at, k.created_at) DESC, k.id DESC LIMIT 6")
        self.assertIn("ix_kz_latest_approved", plan)
        self.assertNotIn("TEMP B-TREE", plan)

    def test_admin_home_totals_unchanged(self):
        self.add(3, month="2026-11", saved=1000.5, hd_app=2, hd_impl=1)
        self.add(2, month="2024-05", saved=200.0, hd_app=4, hd_impl=4)        # an older year
        self.add(4, status="Submitted")
        self.add(1, status="Returned")
        html = self.client_for("admin").get("/").get_data(as_text=True)
        # approved all years: 5; HD implemented 11 of applicable 14 = 79%; saved all years 3,001.5 + 400
        self.assertIn("79%", html)
        self.assertRegex(html, r"3,40[12]")

    def test_dashboard_numbers_follow_every_change(self):
        admin = self.client_for("admin")
        url = "/dashboard/data?fy=2627"
        self.add(2)
        first = admin.get(url).get_json()
        self.assertEqual(admin.get(url).get_json(), first)                    # shared, the same numbers
        self.add(1)
        second = admin.get(url).get_json()
        self.assertNotEqual(second["version"], first["version"])
        self.assertNotEqual(second, first)
        hindi = admin.get(url + "&lang=hi").get_json()                        # never English numbers for Hindi
        self.assertNotEqual(hindi["period"], second["period"])

    def test_approval_queue_shows_the_oldest_first_and_the_full_count(self):
        from kaizen.views import approvals
        conn = self.db()
        for i in range(7):                       # Core Shop has a HOD (H1): these wait for H1
            conn.execute("INSERT INTO kaizens(kaizen_no, status, cell_id, idea, submitted_at) VALUES "
                         "(?, 'Submitted', ?, 'x', ?)", (f"KZ-Q-{i}", self.cell, f"2026-12-0{i + 1} 10:00:00"))
        for i in range(3):                       # HOD step done: these wait for Admin
            conn.execute("INSERT INTO kaizens(kaizen_no, status, cell_id, idea, submitted_at, hod_approved_at) VALUES "
                         "(?, 'Submitted', ?, 'x', ?, '2026-12-10 10:00:00')",
                         (f"KZ-A-{i}", self.cell, f"2026-12-0{i + 1} 09:00:00"))
        conn.commit()
        conn.close()
        old = approvals.QUEUE_LIMIT
        approvals.QUEUE_LIMIT = 5
        try:
            page = self.client_for("H1").get("/approvals/").get_data(as_text=True)
            self.assertIn("Showing the oldest 5 of 7", page)
            self.assertIn("KZ-Q-0", page)
            self.assertNotIn("KZ-Q-6", page)                       # the newest waits for the next round
            self.assertNotIn("KZ-A-0", page)                       # already past the HOD
            page = self.client_for("admin").get("/approvals/").get_data(as_text=True)
            self.assertIn("Showing the oldest 5 of 7", page)       # "Waiting for HOD" list of Admin
            self.assertIn("KZ-A-2", page)                          # all 3 waiting for Admin are shown
            self.assertNotIn("of 3 waiting", page)
        finally:
            approvals.QUEUE_LIMIT = old
        self.assertNotIn("Showing the oldest", self.client_for("H1").get("/approvals/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
