"""
Tests for scripts/import_excel.py using a workbook in the SAME format as the
real "Kaizen monitoring" sheet (headings on row 3, data from row 4).
The rows are made up - no real data is stored in the tests.

Run:  venv\\Scripts\\python -m unittest discover -s tests -v
"""
import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime

from openpyxl import Workbook, load_workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PYTHON = sys.executable

REAL_HEADERS = ["Sr. No.", "Cell Name", "Part Name/\nMachine Name", "P/Q/C/D/S/M", "Pillar Name", "Kaizen Theme",
                "Kaizen Idea", "Before Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)",
                "After Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)", "Benefit",
                "Kaizen Implementation date", "Implemented By",
                "HD Applicability (Other cell/part/machine/plant) Nos.", "HD Implementation status in Nos.",
                "MP worthy\nYes/No", "MP Date", "MP forwarded to DM\nYes/No"]
# Headings of the register download (AFPL "Kaizen monitoring" sheet, columns A-T)
SHEET_HEADERS = ["Sr. No.", "Cell Name", "Part Name/ Machine Name", "P/Q/C/ D/S/M", "Pillar Name", "Kaizen Theme",
                 "Kaizen Idea", "Before Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)",
                 "After Status (Prod/Hr, Set up time, Tool Change Time, PPM, Cost)", "Benefit",
                 "Kaizen Implementation date", "Month", "Implemented By",
                 "HD Applicability (Other cell/part/machine/plant) Nos.", "HD Implementation status in Nos",
                 "MP worthy Yes/No", "MP Date", "MP forwarded to DM Yes/No",
                 "Cost incurred for the kaizen (Rs.)", "Cost saved/year by the kaizen (Rs.)"]


def run_import(db, path, *extra):
    env = dict(os.environ, KAIZEN_DB=db, PYTHONIOENCODING="utf-8")
    return subprocess.run([PYTHON, os.path.join(ROOT, "scripts", "import_excel.py"), path, *extra],
                          capture_output=True, text=True, env=env, cwd=ROOT, encoding="utf-8")


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "imp.db")
        self.xlsx = os.path.join(self.tmp, "old.xlsx")
        wb = Workbook()
        ws = wb.active
        ws.title = "Sheet1 "                    # real file has this name, not "Kaizen all department"
        ws.append(["Aakar Foundry Pvt.Ltd."])
        ws.append(["Kaizen monitoring"])
        ws.append(REAL_HEADERS)
        rows = [
            [1, "CORE SHOP", 50103807, "P", "P.B. Test", "Productivity", "Idea A", "22 shot/hr", "25 shot/hr",
             "3 shot/hr more", datetime(2025, 4, 7), "Test Person", "_", "_", "NO", "NO", "NO"],
            [2, "GDC", "TF-02", "P,C,S,Q", "JH", "Improve Quality ", "Idea B", "b", "a", "c",
             "04.09.2025", "Test Person, Helper One", 8, 8, "NO", "NO", "NO"],
            [3, "FETLING", "Die 5", "P, C", "", "To improve the SMED for die", "Idea C", "b", "a", "c",
             datetime(2025, 6, 1), "", "1(GDC)", 0, "YES", "05-06-2025", "Yes"],
            [4, " core shop", "X", "P,O", "km", "Health and Time management", "Idea D", "b", "a", "c",
             None, "Someone", "NO", "NO", "NO", "NO", "NO"],          # no date -> skipped
            [5, "Heat Treatment", "Y", "S, P,Q,C,D", "SHE", "Safety", "Idea E", "b", "a", "c",
             datetime(2026, 1, 10), "Test Person", 2, 3, "0", None, None],
        ]
        for r in rows:
            ws.append(r)
        ws.append([None, "Total"])
        wb.save(self.xlsx)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for f in os.listdir(ROOT):
            if f.startswith("import_report_") and f.endswith(".xlsx"):
                os.remove(os.path.join(ROOT, f))

    def test_real_format_import(self):
        # Create the DB with one known user so "Implemented By" can be linked
        from kaizen.db import connect, init_schema
        conn = connect(self.db)
        init_schema(conn)
        conn.execute("INSERT INTO users(emp_code, name, password_hash) VALUES ('T1', 'Test Person', 'x')")
        conn.commit()
        conn.close()

        dry = run_import(self.db, self.xlsx, "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("using sheet 'Sheet1'", dry.stdout)
        c = sqlite3.connect(self.db)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 0)   # dry run saved nothing

        res = run_import(self.db, self.xlsx)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Imported: 4", res.stdout)
        self.assertIn("Skipped: 1", res.stdout)
        c.row_factory = sqlite3.Row
        rows = {r["legacy_no"]: r for r in c.execute(
            "SELECT k.*, c.name AS cell, p.name AS pillar, t.name AS theme FROM kaizens k "
            "LEFT JOIN cells c ON c.id = k.cell_id LEFT JOIN pillars p ON p.id = k.pillar_id "
            "LEFT JOIN themes t ON t.id = k.theme_id")}
        r1, r2, r3, r5 = rows["1"], rows["2"], rows["3"], rows["5"]
        self.assertEqual(r1["cell"], "Core Shop")
        self.assertEqual(r1["part_machine"], "50103807")
        self.assertIsNone(r1["pillar_id"])                 # person name is not a pillar
        self.assertEqual(r1["theme"], "Productivity improvement")
        self.assertEqual((r1["hd_applicable"], r1["hd_implemented"]), (0, 0))   # "_" means 0
        self.assertIsNotNone(r1["owner_id"])               # linked to user 'Test Person'
        self.assertEqual(r2["pqcdsm"], "P,Q,C,S")
        self.assertEqual(r2["pillar"], "JH")
        self.assertEqual(r2["theme"], "Quality improvement")
        self.assertEqual(r2["impl_date"], "2025-09-04")
        self.assertEqual(r2["team_members"], "Helper One")
        self.assertEqual(r3["cell"], "Fettling")           # misspelling matched
        self.assertEqual(r3["theme"], "Set-up time reduction")
        self.assertEqual(r3["hd_applicable"], 1)
        self.assertEqual((r3["mp_worthy"], r3["mp_date"], r3["mp_forwarded"]), ("Yes", "2025-06-05", "Yes"))
        self.assertEqual(r5["fy"], "2526")
        self.assertEqual(r5["month_key"], "2026-01")
        self.assertEqual(r5["mp_worthy"], "No")
        nos = sorted(r["kaizen_no"] for r in rows.values())
        self.assertEqual(nos, ["KZ-2526-0001", "KZ-2526-0002", "KZ-2526-0003", "KZ-2526-0004"])
        self.assertTrue(all(r["status"] == "Approved" and r["imported"] == 1 for r in rows.values()))

        # Second run is refused, --replace works
        again = run_import(self.db, self.xlsx)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("--replace", again.stdout)
        rep = run_import(self.db, self.xlsx, "--replace")
        self.assertEqual(rep.returncode, 0, rep.stdout + rep.stderr)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 4)

        # Report lists the skipped row
        report = [f for f in os.listdir(ROOT) if f.startswith("import_report_")]
        self.assertTrue(report)
        ws = load_workbook(os.path.join(ROOT, sorted(report)[-1])).worksheets[1]
        errors = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[1] == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][0], 7)                  # Excel row of the row without a date (4th data row)
        c.close()

    def test_export_can_be_imported_back(self):
        """The portal's register export uses the old headings, so it can be re-imported."""
        from werkzeug.security import generate_password_hash
        from kaizen import create_app
        from kaizen.db import connect
        app = create_app({"TESTING": True, "CSRF_DISABLED": True, "SECRET_KEY": "t",
                          "DATABASE": self.db, "UPLOAD_FOLDER": os.path.join(self.tmp, "up")})
        conn = connect(self.db)
        conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0",
                     (generate_password_hash("pass123"),))
        conn.commit()
        conn.close()
        self.assertEqual(run_import(self.db, self.xlsx).returncode, 0)
        client = app.test_client()
        client.post("/login", data={"emp_code": "admin", "password": "pass123"})
        r = client.get("/reports/register.xlsx")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        ws = wb.active
        # Same layout as AFPL's own "Kaizen monitoring" sheet: columns A-T, headings on row 3
        self.assertEqual([ws.cell(row=3, column=i).value for i in range(1, 21)], SHEET_HEADERS)
        self.assertEqual(ws["C1"].value, "Aakar Foundry Pvt. Ltd.")
        self.assertEqual(ws["C2"].value, "Kaizen monitoring")
        self.assertIn("A1:B2", [str(m) for m in ws.merged_cells.ranges])
        self.assertEqual(len(ws._images), 1)                                   # AF logo
        self.assertEqual(ws["A3"].fill.fgColor.rgb[-6:], "D9D9D9")             # grey headings
        self.assertTrue(ws.column_dimensions["K"].hidden)                      # impl. date hidden as in the sheet
        self.assertEqual(ws.auto_filter.ref, "A3:T7")
        self.assertEqual(ws["L4"].number_format, "mmmm yyyy")                  # Month shows "April 2025"
        self.assertEqual(ws["L4"].value.strftime("%Y-%m"), "2025-04")
        self.assertEqual(ws["Q4"].value, "No")                                 # no MP date -> "No"
        self.assertGreaterEqual(ws.row_dimensions[4].height, 60)
        self.assertEqual(wb.sheetnames, ["Kaizen all department", "Portal details"])
        out = os.path.join(self.tmp, "export.xlsx")
        with open(out, "wb") as f:
            f.write(r.data)
        db2 = os.path.join(self.tmp, "second.db")
        res = run_import(db2, out, "--sheet", "Kaizen all department")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("Imported: 4", res.stdout)
        # Template download for bulk user import
        t = client.get("/settings/users/template.xlsx")
        self.assertEqual(t.status_code, 200)
        self.assertEqual(load_workbook(io.BytesIO(t.data)).active["A1"].value, "Emp Code")


if __name__ == "__main__":
    unittest.main()
