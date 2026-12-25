# -*- coding: utf-8 -*-
"""
Big Excel register downloads are built in a separate process (kaizen/export_worker.py, 2026-12-23),
so other people's pages do not slow down meanwhile. Checked here:
  - the file made by the separate process has exactly the same cells as the one made in the portal;
  - if the separate process fails, the person still gets a correct file (built in the portal) and
    the problem is written to the error log.
The rows are made up - no real data is stored in the tests.
"""
import io
import logging
import unittest
from unittest import mock

from openpyxl import load_workbook

import test_smoke
from kaizen import export_worker
from kaizen.excel import register_workbook
from kaizen.kaizen_service import KAIZEN_SELECT


def cells(xlsx_bytes):
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    return {ws.title: [[c.value for c in row] for row in ws.iter_rows(min_row=3, max_row=ws.max_row)]
            for ws in wb.worksheets}


class ExportWorkerTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        self.app.config["EXPORT_INPROCESS_MAX_ROWS"] = 0          # every download goes to the separate process
        conn = self.db()
        for i in range(40):
            conn.execute("INSERT INTO kaizens(kaizen_no, status, cell_id, part_machine, idea, before_text, after_text, "
                         "benefit, impl_date, month_key, implemented_by, team_members, hd_applicable, cost_saved, "
                         "pillar_id, theme_id) VALUES (?, 'Approved', ?, ?, ?, 'Before', 'After', 'Benefit', "
                         "'2026-11-05', '2026-11', 'Ramesh Patil', ?, 2, ?, ?, ?)",
                         (f"KZ-2627-{i + 1:04d}", self.cell, f"Part {i}", "=HYPERLINK(\"x\")" if i == 3 else f"Idea {i}",
                          "Sunil More" if i % 2 else None, 1000.5 * i, self.pillar, self.theme))
        conn.commit()
        conn.close()

    def in_portal(self):
        with self.app.app_context():
            from kaizen.db import query
            rows = query(KAIZEN_SELECT + " WHERE k.status = 'Approved' ORDER BY k.impl_date, k.id")
            return register_workbook(rows, "AFPL", "test", "Administrator").getvalue()

    def test_separate_process_gives_the_same_file(self):
        r = self.client_for("admin").get("/reports/register.xlsx")
        self.assertEqual(r.status_code, 200)
        got, expected = cells(r.data), cells(self.in_portal())
        self.assertEqual(got["Kaizen all department"], expected["Kaizen all department"])
        self.assertEqual(got["Portal details"][:-1], expected["Portal details"][:-1])     # last row: time stamp
        self.assertEqual(len(got["Kaizen all department"]), 41)                           # headings + 40 rows
        # text that looks like a formula stays text in the separate process too
        ws = load_workbook(io.BytesIO(r.data))["Kaizen all department"]
        self.assertEqual(next(c for c in ws["G"] if str(c.value).startswith("=HYPERLINK")).data_type, "s")

    def test_failure_falls_back_to_the_portal_and_is_logged(self):
        with mock.patch.object(export_worker, "ROOT", self.tmp), self.assertLogs(self.app.logger, logging.ERROR) as log:
            r = self.client_for("admin").get("/reports/register.xlsx")       # "python -m kaizen..." cannot start there
        self.assertEqual(r.status_code, 200)
        self.assertEqual(cells(r.data)["Kaizen all department"], cells(self.in_portal())["Kaizen all department"])
        self.assertIn("separate process failed", "\n".join(log.output))

    def test_small_downloads_stay_in_the_portal(self):
        self.app.config["EXPORT_INPROCESS_MAX_ROWS"] = 1000
        with mock.patch.object(export_worker.subprocess, "run", side_effect=AssertionError("not expected")):
            self.assertEqual(self.client_for("admin").get("/reports/register.xlsx").status_code, 200)


if __name__ == "__main__":
    unittest.main()
