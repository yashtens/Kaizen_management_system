"""
Smoke tests for the AFPL Kaizen Portal - checks the main workflow end to end
on a temporary database.

Run:  venv\\Scripts\\python -m unittest discover -s tests -v
"""
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openpyxl import Workbook, load_workbook  # noqa: E402
from PIL import Image  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

from kaizen import create_app  # noqa: E402
from kaizen.db import connect  # noqa: E402
from kaizen.helpers import fy_of, normalise_pqcdsm, smart_title  # noqa: E402

TODAY = date.today().isoformat()


class PortalTest(unittest.TestCase):
    """Fresh database + test users, and helpers. No tests here: other test files build on it."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = create_app({
            "TESTING": True, "CSRF_DISABLED": True, "SECRET_KEY": "test",
            "DATABASE": os.path.join(self.tmp, "t.db"), "UPLOAD_FOLDER": os.path.join(self.tmp, "up"),
        })
        conn = connect(self.app.config["DATABASE"])
        cell = conn.execute("SELECT id FROM cells WHERE name = 'Core Shop'").fetchone()[0]
        other_cell = conn.execute("SELECT id FROM cells WHERE name = 'Fettling'").fetchone()[0]
        pw = generate_password_hash("pass123")
        # Supervisor, HOD and Admin may log in (Supervisors: see test_supervisor.py). E1 / E2 are HODs of OTHER departments who enter kaizens;
        # the Core Shop kaizens they enter still need H1 (Core Shop HOD) first, then Admin.
        e1_cell = conn.execute("INSERT INTO cells(name) VALUES ('Test Bay')").lastrowid
        for code, name, role, c, dl in [("E1", "Ramesh Patil", "hod", e1_cell, 0),
                                        ("E2", "Sunil More", "hod", other_cell, 0),
                                        ("H1", "Core Hod", "hod", cell, 1),
                                        ("C1", "Kaizen Sir", "coordinator", None, 1)]:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                         "must_change_password) VALUES (?, ?, ?, ?, ?, ?, 0)", (code, name, pw, role, c, dl))
        conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE emp_code = 'admin'", (pw,))
        conn.commit()
        self.cell, self.other_cell, self.e1_cell = cell, other_cell, e1_cell
        self.pillar = conn.execute("SELECT id FROM pillars WHERE name = 'JH'").fetchone()[0]
        self.theme = conn.execute("SELECT id FROM themes WHERE name = 'Cost saving'").fetchone()[0]
        self.other_theme = conn.execute("SELECT id FROM themes WHERE name = 'Other'").fetchone()[0]
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- helpers
    def client_for(self, code):
        c = self.app.test_client()
        r = c.post("/login", data={"emp_code": code, "password": "pass123"})
        self.assertEqual(r.status_code, 302, f"login failed for {code}")
        return c

    def machine(self, name, cell=None):
        """Part / machine names now come from a master list, so make sure the name is in it."""
        conn = self.db()
        row = conn.execute("SELECT id FROM machines WHERE name = ?", (name,)).fetchone()
        mid = row[0] if row else conn.execute(
            "INSERT INTO machines(name, cell_id) VALUES (?, ?)", (name, cell)).lastrowid
        conn.commit()
        conn.close()
        return mid

    def form(self, **over):
        name = over.pop("part_machine", "Cylinder head HPDC-3")
        data = {"cell_id": self.cell, "machine_id": self.machine(name, over.get("cell_id") or self.cell),
                "pqcdsm": ["Q", "P"],
                "pillar_id": self.pillar, "theme_id": self.theme, "idea": "Added poka-yoke",
                "before_text": "Wrong loading", "after_text": "No wrong loading", "benefit": "Zero rejection",
                "impl_date": TODAY, "implemented_by": "Ramesh Patil", "hd_applicable": "3", "hd_implemented": "1", "mp_worthy": "No",
                "cost_incurred": "500", "cost_saved": "120000", "before_ppm": "1200", "after_ppm": "0"}
        data.update(over)
        return data

    def db(self):
        return connect(self.app.config["DATABASE"])


class SmokeTest(PortalTest):
    """The main portal workflow, pages, security and settings."""

    # ---------------------------------------------------------------- tests
    def test_helpers(self):
        self.assertEqual(normalise_pqcdsm("P/Q/C/D")[0], "P,Q,C,D")
        self.assertEqual(normalise_pqcdsm("Q,P")[0], "P,Q")
        self.assertEqual(normalise_pqcdsm(" p, c ")[0], "P,C")
        self.assertEqual(normalise_pqcdsm("Quality & Safety")[0], "Q,S")
        self.assertEqual(smart_title("  CORE   SHOP "), "Core Shop")
        self.assertEqual(smart_title("hpdc cell"), "HPDC Cell")
        self.assertEqual(fy_of(date(2025, 4, 1)), "2526")
        self.assertEqual(fy_of(date(2026, 3, 31)), "2526")

    def test_login_required_and_wrong_password(self):
        c = self.app.test_client()
        self.assertEqual(c.get("/").status_code, 302)
        r = c.post("/login", data={"emp_code": "E1", "password": "bad"}, follow_redirects=True)
        self.assertIn(b"Wrong employee code or password", r.data)

    def test_full_workflow(self):
        emp = self.client_for("E1")
        # Validation: future date, HD implemented > applicable, no PQCDSM
        future = (date.today() + timedelta(days=3)).isoformat()
        r = emp.post("/kaizen/new", data=self.form(impl_date=future, hd_implemented="5", pqcdsm=[],
                                                   action="submit"))
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"cannot be a future date", r.data)
        self.assertIn(b"HD implemented cannot be more", r.data)
        self.assertIn(b"Tick at least one", r.data)
        # "Other" theme needs text
        r = emp.post("/kaizen/new", data=self.form(theme_id=self.other_theme, action="submit"))
        self.assertIn(b"you selected", r.data)

        # Submit with photo, then "Submit & Add Another"
        buf = io.BytesIO()
        Image.new("RGB", (3000, 2000), "red").save(buf, "JPEG")
        buf.seek(0)
        data = self.form(action="submit")
        data["before_photo"] = (buf, "before.jpg")
        r = emp.post("/kaizen/new", data=data, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        r = emp.post("/kaizen/new", data=self.form(action="submit_add", part_machine="Core box 7"))
        self.assertIn("again=1", r.headers["Location"])
        r = emp.get("/kaizen/new?again=1")
        self.assertIn(b'value="%s"' % TODAY.encode(), r.data)
        # Draft with incomplete data is allowed
        r = emp.post("/kaizen/new", data={"action": "draft", "idea": "half idea"})
        self.assertEqual(r.status_code, 302)

        conn = self.db()
        rows = conn.execute("SELECT * FROM kaizens ORDER BY id").fetchall()
        fy = fy_of(date.today())
        self.assertEqual(rows[0]["kaizen_no"], f"KZ-{fy}-0001")
        self.assertEqual(rows[1]["kaizen_no"], f"KZ-{fy}-0002")
        self.assertEqual(rows[0]["pqcdsm"], "P,Q")
        self.assertIsNotNone(rows[0]["before_photo"])
        self.assertIsNone(rows[2]["kaizen_no"])      # draft has no number
        self.assertEqual(rows[2]["status"], "Draft")
        photo = os.path.join(self.app.config["UPLOAD_FOLDER"], rows[0]["before_photo"])
        with Image.open(photo) as im:
            self.assertLessEqual(max(im.size), 1600)
        k1, k2 = rows[0]["id"], rows[1]["id"]

        # Employee can edit own submitted kaizen; other employee cannot
        r = emp.post(f"/kaizen/{k1}/edit", data=self.form(action="submit", benefit="Zero rejection, 2 min saved"))
        self.assertEqual(r.status_code, 302)
        other = self.client_for("E2")
        self.assertEqual(other.get(f"/kaizen/{k1}/edit").status_code, 403)
        self.assertEqual(other.get(f"/kaizen/{k1}").status_code, 403)   # not approved yet

        # E1 is HOD of another department (Test Bay): cannot approve this Core Shop kaizen,
        # and a HOD never reaches Settings or the Audit log (server-side block)
        self.assertEqual(emp.post(f"/approvals/{k1}/approve").status_code, 403)
        self.assertEqual(emp.get("/settings/").status_code, 403)
        self.assertEqual(emp.get("/audit").status_code, 403)

        # HOD of the department approves one, returns the other
        hod = self.client_for("H1")
        r = hod.get("/approvals/")
        self.assertIn(b"Cylinder head", r.data)
        self.assertEqual(hod.post(f"/approvals/{k1}/approve", data={}).status_code, 302)
        r = hod.post(f"/approvals/{k2}/return", data={"remarks": ""}, follow_redirects=True)
        self.assertIn(b"Please write remarks", r.data)
        hod.post(f"/approvals/{k2}/return", data={"remarks": "Add HD details"})
        # HOD of another dept cannot approve E2's kaizen (different cell)
        r2 = other.post("/kaizen/new", data=self.form(action="submit", cell_id=self.other_cell))
        k3 = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        self.assertEqual(hod.post(f"/approvals/{k3}/approve").status_code, 403)

        # Step 1 (HOD) done: still 'Submitted', now waiting for Admin; the employee can no longer change it
        row = conn.execute("SELECT status, hod_approved_at FROM kaizens WHERE id = ?", (k1,)).fetchone()
        self.assertEqual(row[0], "Submitted")
        self.assertTrue(row[1])
        self.assertEqual(emp.get(f"/kaizen/{k1}/edit").status_code, 403)
        self.assertEqual(hod.post(f"/approvals/{k1}/approve").status_code, 403)    # HOD step already done
        # Step 2: Admin / coordinator gives the final approval
        coord = self.client_for("C1")
        self.assertIn(b"Cylinder head", coord.get("/approvals/").data)
        self.assertEqual(coord.post(f"/approvals/{k1}/approve").status_code, 302)

        status = {r["id"]: r["status"] for r in conn.execute("SELECT id, status FROM kaizens")}
        self.assertEqual(status[k1], "Approved")
        self.assertEqual(status[k2], "Returned")

        # Approved kaizen: employee can no longer edit -> correction request
        self.assertEqual(emp.get(f"/kaizen/{k1}/edit").status_code, 403)
        r = emp.post(f"/kaizen/{k1}/correction", data={"request_text": "HD implemented should be 2"})
        self.assertEqual(r.status_code, 302)
        coord = self.client_for("C1")
        r = coord.get("/approvals/")
        self.assertIn(b"HD implemented should be 2", r.data)
        cid = conn.execute("SELECT id FROM correction_requests").fetchone()[0]
        r = coord.post(f"/kaizen/{k1}/edit?correction={cid}", data=self.form(action="save", hd_implemented="2"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(conn.execute("SELECT status FROM correction_requests").fetchone()[0], "Done")
        self.assertEqual(conn.execute("SELECT hd_implemented FROM kaizens WHERE id = ?", (k1,)).fetchone()[0], 2)

        # Returned kaizen resubmitted by employee; its HOD approves again, then the coordinator bulk-approves
        # (k3 was entered by the Fettling HOD for the own department, so its HOD step is already done)
        emp.post(f"/kaizen/{k2}/edit", data=self.form(action="submit", part_machine="Core box 7"))
        hod.post(f"/approvals/{k2}/approve")
        r = coord.post("/approvals/bulk-approve", data={"ids": [str(k2), str(k3)]})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM kaizens WHERE status = 'Approved'").fetchone()[0], 3)

        # Register: employee sees approved, filters work
        r = other.get(f"/register?letter=Q&cell={self.cell}")
        self.assertIn(b"Cylinder head", r.data)
        r = other.get("/register?letter=S")
        self.assertNotIn(b"Cylinder head", r.data)

        # Dashboard data
        j = other.get("/dashboard/data").get_json()
        self.assertEqual(j["kpi"]["total"], 3)
        self.assertEqual(j["kpi"]["hd_impl"], 4)
        self.assertEqual(sum(j["charts"]["pqcdsm"]["series"][0]["data"]), 6)
        self.assertEqual(j["charts"]["status"]["series"][0]["data"][1], 3)
        # Power BI style extras: every visual present, cross-filters work, live version check
        for key in ("cumulative", "pillar_share", "cost_dept", "improvement", "mp_funnel", "ageing", "turnaround"):
            self.assertIn(key, j["charts"])
        self.assertEqual(sum(r["kaizens"] for r in j["tables"]["scorecard"]), 3)
        self.assertEqual(j["charts"]["improvement"]["series"][0]["data"], [100.0])     # PPM 1200 -> 0
        cum = j["charts"]["cumulative"]["series"][0]["data"]
        self.assertEqual([v for v in cum if v is not None][-1], 3 + 4)      # stops at the current month
        self.assertTrue(all(v is None for v in cum[cum.index(7) + 1:]) if 7 in cum else False)
        self.assertEqual(other.get("/dashboard/data?letter=S").get_json()["kpi"]["total"], 0)
        self.assertEqual(other.get("/dashboard/data?letter=Q").get_json()["kpi"]["total"], 3)
        self.assertEqual(other.get(f"/dashboard/data?cell={self.cell}").get_json()["kpi"]["total"], 2)
        self.assertEqual(other.get(f"/dashboard/data?cell={self.other_cell}").get_json()["kpi"]["total"], 1)
        self.assertEqual(other.get("/dashboard/data?who=nobody&theme=1").status_code, 200)
        v1 = other.get("/dashboard/version").get_json()["v"]
        self.assertEqual(v1, j["version"])
        conn.execute("INSERT OR REPLACE INTO monthly_targets(month_key, target) VALUES (?, 10)", (TODAY[:7],))
        conn.commit()
        self.assertNotEqual(other.get("/dashboard/version").get_json()["v"], v1)
        self.assertEqual(other.get("/dashboard/data").get_json()["kpi"]["target_sum"], 10)
        jc = other.get(f"/dashboard/data?cell={self.cell}").get_json()      # plant target not compared to one dept
        self.assertTrue(jc["kpi"]["target_hidden"])
        self.assertIsNone(jc["kpi"]["achieved_pct"])
        self.assertFalse(any(jc["charts"]["target"]["target"]))

        # Exports: coordinator gets all, HOD only own department
        r = coord.get("/reports/register.xlsx")
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.data)).active
        self.assertEqual(ws["A3"].value, "Sr. No.")
        self.assertEqual(ws["C2"].value, "Kaizen monitoring")              # logo in A1:B2, titles over C:T
        self.assertEqual(ws.max_row, 3 + 3)
        r = hod.get(f"/reports/register.xlsx?cell={self.other_cell}")      # tries another dept
        ws = load_workbook(io.BytesIO(r.data)).active
        self.assertEqual(ws.max_row, 3 + 2)                                 # still only Core Shop rows
        r = coord.get("/reports/summary.xlsx")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        self.assertEqual(wb.sheetnames, ["Kaizen summary", "Pillarwise Kaizen status"])
        self.assertEqual(coord.get("/reports/dashboard-pdf").status_code, 200)

        # Audit log has the actions, including downloads
        actions = {r[0] for r in conn.execute("SELECT DISTINCT action FROM audit_log")}
        for a in ("create", "edit", "approve", "return", "download", "correction_request"):
            self.assertIn(a, actions)
        admin = self.client_for("admin")
        self.assertEqual(admin.get("/audit?action=download").status_code, 200)
        conn.close()

    def test_settings_and_users(self):
        coord = self.client_for("C1")
        r = coord.post("/settings/masters/cells", data={"op": "add", "name": "  heat   TREATMENT "},
                       follow_redirects=True)
        self.assertIn(b"Heat Treatment", r.data)
        r = coord.post("/settings/masters/cells", data={"op": "add", "name": "HEAT TREATMENT"},
                       follow_redirects=True)
        self.assertIn(b"already exists", r.data)
        # Coordinator cannot create an admin or grant download
        r = coord.post("/settings/users/new", data={"emp_code": "X1", "name": "x y", "role": "admin",
                                                    "password": "abcdef"}, follow_redirects=True)
        self.assertIn(b"cannot give this role", r.data)
        r = coord.post("/settings/users/new", data={"emp_code": "X2", "name": "new person", "role": "hod",
                                                    "cell_id": self.cell, "password": "abcdef", "can_download": "1"})
        self.assertEqual(r.status_code, 302)
        r = coord.post("/settings/users/new", data={"emp_code": "X3", "name": "second hod", "role": "hod",
                                                    "cell_id": self.cell, "password": "abcdef"})
        self.assertEqual(r.status_code, 302)
        conn = self.db()
        # The coordinator's tick is ignored: download follows the role rule (HOD = yes); only Admin changes it
        dl = dict(conn.execute("SELECT emp_code, can_download FROM users WHERE emp_code IN ('X2', 'X3')").fetchall())
        self.assertEqual(dl, {"X2": 1, "X3": 1})
        # Targets
        fy = fy_of(date.today())
        s = 2000 + int(fy[:2])
        r = coord.post("/settings/targets", data={"fy": fy, f"t_{s}-04": "40", f"t_{s}-05": "45"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(conn.execute("SELECT target FROM monthly_targets WHERE month_key = ?",
                                      (f"{s}-05",)).fetchone()[0], 45)
        # Bulk user import
        wb = Workbook()
        ws = wb.active
        ws.append(["Emp Code", "Name", "Department", "Role", "Download"])
        ws.append([2001, "ANITA SHINDE", "CORE SHOP", "HOD", "No"])
        ws.append([2002, "Vikas Rao", "Unknown Dept", "HOD", ""])          # HOD without a valid department
        ws.append(["", "No Code", "", "", ""])
        ws.append([2003, "Blank Role", "Fettling", "", ""])                 # blank role = HOD
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r = coord.post("/settings/users/import", data={"file": (buf, "u.xlsx"), "initial_password": "start123"},
                       content_type="multipart/form-data")
        self.assertIn(b"Added: <strong>2</strong>", r.data)
        self.assertIn(b"a HOD needs a department", r.data)
        row = conn.execute("SELECT name, cell_id, role FROM users WHERE emp_code = '2001'").fetchone()
        self.assertEqual(tuple(row), ("Anita Shinde", self.cell, "hod"))
        self.assertEqual(conn.execute("SELECT role FROM users WHERE emp_code = '2003'").fetchone()[0], "hod")
        self.assertIsNone(conn.execute("SELECT 1 FROM users WHERE emp_code = '2002'").fetchone())
        # New user must change password at first login
        c = self.app.test_client()
        r = c.post("/login", data={"emp_code": "2001", "password": "start123"})
        r = c.get("/")
        self.assertIn("/change-password", r.headers["Location"])
        conn.close()

    def test_every_page_renders(self):
        """Open every page as each role - catches template errors."""
        emp = self.client_for("E1")
        emp.post("/kaizen/new", data=self.form(action="submit"))
        emp.post("/kaizen/new", data=self.form(action="submit", mp_worthy="Yes", mp_date=TODAY,
                                               theme_id=self.other_theme, theme_other="Ergonomics"))
        emp.post("/kaizen/new", data={"action": "draft"})
        coord = self.client_for("C1")
        coord.post("/approvals/1/approve")
        emp.post("/kaizen/1/correction", data={"request_text": "please change pillar"})
        self.app.test_client().post("/forgot", data={"emp_code": "E2", "note": "lost"})
        common = ["/", "/kaizen/new", "/kaizen/new?copy=1", "/my", "/my?status=Draft", "/kaizen/1",
                  "/register", "/register?fy=&status=all", "/dashboard", "/dashboard/data?fy=2526&cell=1",
                  "/change-password", "/api/parts?q=cyl", "/api/kaizen-search?q=KZ"]
        for path in common + ["/kaizen/2/edit", "/kaizen/3/edit", "/kaizen/3"]:
            self.assertEqual(emp.get(path).status_code, 200, path)
        manager_pages = ["/approvals/", "/kaizen/1/edit?correction=1", "/reports/", "/reports/dashboard-pdf",
                         "/settings/", "/settings/masters/cells", "/settings/masters/pillars",
                         "/settings/masters/themes", "/settings/targets", "/settings/users", "/settings/users/new",
                         "/settings/users/2", "/settings/users/import", "/settings/password-requests"]
        for path in common + manager_pages:
            self.assertEqual(coord.get(path).status_code, 200, path)
        admin = self.client_for("admin")
        for path in ["/audit", "/audit?q=kaizen&action=create", "/settings/users/1"]:
            self.assertEqual(admin.get(path).status_code, 200, path)
        anon = self.app.test_client()
        for path in ["/login", "/forgot"]:
            self.assertEqual(anon.get(path).status_code, 200, path)
        self.assertEqual(anon.get("/kaizen/999").status_code, 302)
        self.assertEqual(admin.get("/kaizen/999").status_code, 404)

    def test_security_review_fixes(self):
        """Regression tests for the issues found in the code review."""
        conn = self.db()
        emp, hod, coord = self.client_for("E1"), self.client_for("H1"), self.client_for("C1")
        other = self.client_for("E2")

        # Drafts are private: HOD and coordinator cannot view, edit or approve them
        emp.post("/kaizen/new", data=self.form(action="draft", part_machine="ZZSECRETDRAFTPART"))
        draft = conn.execute("SELECT id FROM kaizens WHERE status = 'Draft'").fetchone()[0]
        for c in (hod, coord):
            self.assertEqual(c.get(f"/kaizen/{draft}").status_code, 403)
            self.assertEqual(c.get(f"/kaizen/{draft}/edit").status_code, 403)
            self.assertEqual(c.post(f"/kaizen/{draft}/edit", data=self.form(action="approve")).status_code, 403)
        self.assertEqual(conn.execute("SELECT status FROM kaizens WHERE id = ?", (draft,)).fetchone()[0], "Draft")
        # ... and their part names do not appear in other people's suggestions
        self.assertNotIn("ZZSECRETDRAFTPART", other.get("/api/parts?q=ZZSECRET").get_data(as_text=True))
        self.assertIn("ZZSECRETDRAFTPART", emp.get("/api/parts?q=ZZSECRET").get_data(as_text=True))

        # HOD cannot move a kaizen to another department while approving it
        emp.post("/kaizen/new", data=self.form(action="submit"))
        k1 = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        hod.post(f"/kaizen/{k1}/edit", data=self.form(action="approve", cell_id=self.other_cell))
        row = conn.execute("SELECT cell_id, status, hod_approved_at FROM kaizens WHERE id = ?", (k1,)).fetchone()
        self.assertEqual((row["cell_id"], row["status"]), (self.cell, "Submitted"))   # HOD step: waits for Admin
        self.assertTrue(row["hod_approved_at"])

        # HOD does not see other departments' pending kaizens in the Register
        other.post("/kaizen/new", data=self.form(action="submit", cell_id=self.other_cell, part_machine="OTHERDEPTPART"))
        self.assertNotIn(b"OTHERDEPTPART", hod.get("/register?status=Submitted").data)
        self.assertNotIn(b"OTHERDEPTPART", hod.get("/register?status=all").data)
        self.assertIn(b"OTHERDEPTPART", coord.get("/register?status=Submitted").data)

        # Odd input never gives a 500
        for path in ["/register?cell=%C2%B2", "/register?cell=99999999999999999999", "/dashboard/data?cell=%C2%B2",
                     "/dashboard/data?pillar=99999999999999999999", "/my?page=99999999999999999999",
                     f"/kaizen/{k1}/edit?correction=%C2%B2", "/register?page=abc"]:
            self.assertLess(coord.get(path).status_code, 500, path)
        for bad in ("inf", "1e400", "nan", "99999999999999999999"):
            r = emp.post("/kaizen/new", data=self.form(action="submit", hd_applicable=bad, cost_saved=bad))
            self.assertEqual(r.status_code, 200, bad)              # form shown again with an error
        self.assertEqual(coord.post("/approvals/bulk-approve", data={"ids": ["²"]}).status_code, 302)
        self.assertLess(coord.post("/kaizen/new", data=self.form(action="submit", cell_id="99999999999999999999"))
                        .status_code, 500)
        self.assertLess(coord.post("/settings/targets", data={"fy": "2526", "t_2025-04": "99999999999999999999"})
                        .status_code, 500)
        r = coord.post("/settings/users/import", data={"file": (io.BytesIO(b"not excel"), "x.xlsx"),
                                                        "initial_password": "start123"},
                       content_type="multipart/form-data")
        self.assertIn(b"could not be read", r.data)

        # Text starting with "=" stays text in the Excel export
        emp.post("/kaizen/new", data=self.form(action="submit", idea='=HYPERLINK("http://x","click")'))
        kx = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        self.client_for("H1").post(f"/approvals/{kx}/approve")      # HOD first, then the final approval
        coord.post(f"/approvals/{kx}/approve")
        ws = load_workbook(io.BytesIO(coord.get("/reports/register.xlsx").data)).active
        ideas = [ws.cell(row=r, column=7) for r in range(4, ws.max_row + 1)]
        cell = next(c for c in ideas if str(c.value).startswith("=HYPERLINK"))
        self.assertEqual(cell.data_type, "s")

        # Coordinator bulk import cannot change download rights of existing users
        conn.execute("UPDATE users SET can_download = 1 WHERE emp_code = 'E2'")
        conn.commit()
        wb = Workbook()
        wsu = wb.active
        wsu.append(["Emp Code", "Name", "Department", "Role", "Download"])
        wsu.append(["E2", "Sunil More", "Fettling", "HOD", "No"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        coord.post("/settings/users/import", data={"file": (buf, "u.xlsx"), "initial_password": "start123"},
                   content_type="multipart/form-data")
        self.assertEqual(conn.execute("SELECT can_download FROM users WHERE emp_code = 'E2'").fetchone()[0], 1)

        # Names with quotes are never placed inside JavaScript
        coord.post("/settings/masters/themes", data={"op": "add", "name": "x');alert(1);('"})
        html = coord.get("/settings/masters/themes").get_data(as_text=True)
        self.assertNotIn("onsubmit=\"return confirm('Delete", html)
        self.assertIn('data-confirm="Delete “x&#39;);alert(1);(&#39;”? This cannot be undone."', html)

        # Inactive department is kept when a user is edited
        conn.execute("UPDATE cells SET active = 0 WHERE id = ?", (self.e1_cell,))
        conn.commit()
        e1 = conn.execute("SELECT id FROM users WHERE emp_code = 'E1'").fetchone()[0]
        page = coord.get(f"/settings/users/{e1}").get_data(as_text=True)  # user E1, in that cell
        self.assertIn("(inactive)", page)
        conn.close()

    def test_csrf_enforced(self):
        self.app.config["CSRF_DISABLED"] = False
        c = self.app.test_client()
        r = c.post("/login", data={"emp_code": "E1", "password": "pass123"})
        self.assertEqual(r.status_code, 400)

    def test_supervisor_hod_and_admin_log_in(self):
        """Supervisor (stored as 'employee'), HOD and Admin have a login (Supervisor added 2026-12-23)."""
        with closing(self.db()) as conn:
            conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, must_change_password) "
                         "VALUES ('S1', 'Core Supervisor', ?, 'employee', ?, 0)",
                         (generate_password_hash("pass123"), self.cell))
            conn.commit()
        anon = self.app.test_client()
        r = anon.post("/login", data={"emp_code": "S1", "password": "pass123"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(anon.get("/").status_code, 200)
        # A session that is open ends at the next click when Admin deactivates the login
        hod = self.client_for("H1")
        with closing(self.db()) as conn:
            conn.execute("UPDATE users SET active = 0 WHERE emp_code = 'H1'")
            conn.commit()
        self.assertEqual(hod.get("/").status_code, 302)
        # Admin can change a Supervisor into a HOD (or Admin)
        admin = self.client_for("admin")
        with closing(self.db()) as conn:
            sid = conn.execute("SELECT id FROM users WHERE emp_code = 'S1'").fetchone()[0]
        form = admin.get(f"/settings/users/{sid}").get_data(as_text=True)
        for role in ("employee", "hod", "admin"):
            self.assertIn(f'value="{role}"', form)

    def test_admin_decides_who_gets_a_login(self):
        admin, coord = self.client_for("admin"), self.client_for("C1")
        # The role list offers Supervisor ('employee'), HOD and Admin (and Admin only to Admin)
        page = admin.get("/settings/users/new").get_data(as_text=True)
        self.assertIn('value="employee"', page)
        self.assertIn('value="hod"', page)
        self.assertIn('value="admin"', page)
        self.assertNotIn('value="coordinator"', page)
        cpage = coord.get("/settings/users/new").get_data(as_text=True)
        self.assertNotIn('value="admin"', cpage)
        self.assertIn('value="employee"', cpage)
        # A Supervisor and a HOD both need a department
        r = admin.post("/settings/users/new", data={"emp_code": "X3", "name": "sup", "role": "employee",
                                                    "password": "abcdef"})
        self.assertIn(b"A Supervisor must have a department", r.data)
        r = admin.post("/settings/users/new", data={"emp_code": "X4", "name": "no dept", "role": "hod",
                                                    "password": "abcdef"})
        self.assertIn(b"A HOD must have a department", r.data)
        r = admin.post("/settings/users/new", data={"emp_code": "X5", "name": "new hod", "role": "hod",
                                                    "cell_id": self.cell, "password": "abcdef"})
        self.assertEqual(r.status_code, 302)
        # Bulk import: blank role = HOD, Supervisor rows taken, HODs without a department refused
        wb = Workbook()
        ws = wb.active
        ws.append(["Emp Code", "Name", "Department", "Role", "Download"])
        ws.append(["N1", "blank role", "Core Shop", None, "No"])
        ws.append(["N2", "new sup", "Core Shop", "Supervisor", "No"])
        ws.append(["N3", "no dept", None, "HOD", "No"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r = admin.post("/settings/users/import", data={"file": (buf, "u.xlsx"), "initial_password": "start123"},
                       content_type="multipart/form-data")
        text = r.get_data(as_text=True)
        self.assertIn("a HOD needs a department", text)
        with closing(self.db()) as conn:
            got = {r[0]: r[1] for r in conn.execute(
                "SELECT emp_code, role FROM users WHERE emp_code IN ('N1', 'N2', 'N3')")}
        self.assertEqual(got, {"N1": "hod", "N2": "employee"})

    def test_hod_entry_for_own_department_goes_straight_to_admin(self):
        hod = self.client_for("H1")
        r = hod.post("/kaizen/new", data=self.form(action="submit"))         # Core Shop = H1's own department
        self.assertEqual(r.status_code, 302)
        with closing(self.db()) as conn:
            k = conn.execute("SELECT id, status, hod_approved_by, hod_approved_at FROM kaizens").fetchone()
            h1 = conn.execute("SELECT id FROM users WHERE emp_code = 'H1'").fetchone()[0]
        self.assertEqual((k["status"], k["hod_approved_by"]), ("Submitted", h1))
        self.assertTrue(k["hod_approved_at"])
        self.assertEqual(hod.post(f"/approvals/{k['id']}/approve").status_code, 403)   # HOD step already done
        self.assertEqual(self.client_for("C1").post(f"/approvals/{k['id']}/approve").status_code, 302)
        with closing(self.db()) as conn:
            self.assertEqual(conn.execute("SELECT status FROM kaizens").fetchone()[0], "Approved")
        # A draft is not an approval: the HOD step is set only when it is submitted
        hod.post("/kaizen/new", data=self.form(action="draft"))
        with closing(self.db()) as conn:
            d = conn.execute("SELECT hod_approved_at FROM kaizens WHERE status = 'Draft'").fetchone()
        self.assertIsNone(d[0])

    def test_sign_up_is_closed_only_admin_gives_logins(self):
        anon = self.app.test_client()
        page = anon.get("/login").get_data(as_text=True)
        self.assertNotIn("Sign up", page)
        self.assertNotIn("/signup", page)
        self.assertIn("Logins are given by Admin only (Supervisor, HOD or Admin)", page)
        # old links: back to login with an explanation; nothing is created
        r = anon.post("/signup", data={"emp_code": "N77", "name": "new joinee", "cell_id": self.cell,
                                       "role": "hod", "password": "secret9", "confirm_password": "secret9"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers["Location"])
        self.assertIn(b"given by Admin only", anon.get("/login").data)
        with closing(self.db()) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM users WHERE emp_code = 'N77'").fetchone())

        # an old pending request can still be handled; approving it gives a HOD login
        with closing(self.db()) as conn:
            uid = conn.execute(
                "INSERT INTO users(emp_code, name, password_hash, role, cell_id, active, signup_status) "
                "VALUES ('N78', 'Old Request', ?, 'employee', ?, 0, 'Pending')",
                (generate_password_hash("secret9"), self.cell)).lastrowid
            conn.commit()
        r = anon.post("/login", data={"emp_code": "N78", "password": "secret9"})
        self.assertIn(b"waiting for approval", r.data)
        coord = self.client_for("C1")
        self.assertIn(b"Sign-up requests", coord.get("/settings/").data)      # tile only while one is waiting
        coord.post("/settings/signups", data={"op": "approve", "id": uid, "cell_id": self.other_cell})
        with closing(self.db()) as conn:
            u = conn.execute("SELECT role, active, signup_status, cell_id FROM users WHERE id = ?", (uid,)).fetchone()
        self.assertEqual(tuple(u), ("hod", 1, None, self.other_cell))
        self.assertEqual(anon.post("/login", data={"emp_code": "N78", "password": "secret9"}).status_code, 302)
        self.assertNotIn(b"Sign-up requests", coord.get("/settings/").data)
        self.assertEqual(self.client_for("H1").get("/settings/signups").status_code, 403)


if __name__ == "__main__":
    unittest.main()
