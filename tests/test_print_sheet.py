# -*- coding: utf-8 -*-
"""
Printed KAIZEN IDEA SHEET (2026-12-25): "Print sheet" shows the kaizen in the layout of the company's Excel sheet
(form F/AFPL/QAS/48, "Audto supression and iOT.xlsx") on one A4 portrait page, for every login that may view the
kaizen. 2026-12-25 (2nd request): the kaizen page itself shows the sheet too (with the yellow vendor header), and
Ctrl+P on it prints the same sheet.
"""
import os
import re
import subprocess
import tempfile
import unittest

import test_smoke
import test_voice
from kaizen.kaizen_service import sheet_view


class SheetTest(test_smoke.PortalTest):

    def kaizen(self, **extra):
        vals = dict(kaizen_no="KZ-2627-0037", status="Approved", cell_id=self.cell, pillar_id=self.pillar,
                    idea="Automatic fire detection with hooter", implemented_by="Roshan Chaudhari",
                    team_members="Raj Arnalkar, Bablu Kumar, roshan chaudhari", impl_date="2026-05-01",
                    month_key="2026-05", pqcdsm="P,S", loss_no="7", kaizen_type="Kaizen", before_text="Manual detection",
                    countermeasure="Auto suppression fitted", benefit="P: less breakdown", why1="Short circuit",
                    why3="Manual response", root_cause="No auto detection", results_text="Response 5-10 s",
                    sustain_what="Check system", sustain_how="PM checklist", sustain_frequency="Monthly",
                    material_cost=180000, labour_cost=8000, bench_mark="Manual extinguisher",
                    kaizen_start="2026-05-01", kaizen_finish="2026-05-02", circle_no="C-12", equipment_no="EQ-9",
                    equipment_name="LT Panel", cell_no="4", cell_name_text="LT Room", operation="Utility Area",
                    reg_no="R-55", registered_by="Kaizen Cell", before_ppm=1200, after_ppm=300)
        vals.update(extra)
        conn = self.db()
        kid = conn.execute(f"INSERT INTO kaizens({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                           list(vals.values())).lastrowid
        conn.execute("INSERT INTO hd_plan(kaizen_id, equipment, target_date, responsibility, status, sort_order) "
                     "VALUES (?, 'LT Panel 1,2', '2026-10-31', 'Maintenance', 'In process', 0)", (kid,))
        conn.commit()
        conn.close()
        return kid

    def test_sheet_has_every_box_of_the_paper_form(self):
        kid = self.kaizen()
        html = self.client_for("admin").get(f"/kaizen/{kid}/sheet").get_data(as_text=True)
        for label in ["Vendor Code :", "116814", "Vendor Name :", "Aakar Foundry Pvt.Ltd.", "BAVA CHAKAN CLUSTER",
                      "KAIZEN IDEA SHEET", "CIRCLE NO.\\NAME", "Activity", "Loss no.", "Result :", "Type :", "EQP NO.",
                      "EQP NAME", "KAIZEN NO.:", "CELL NO.:", "CELL NAME", "OPERATION :", "KAIZEN THEME:", "IDEA:",
                      "PROBLEM / PRESENT STATUS:", "COUNTERMEASURE:", "BENCH MARK", "TARGET", "KAIZEN START",
                      "FINISHED :", "NOTE :", "TEAM MEMBERS:", "BENEFITS:", "WHY WHY ANALYSIS :", "ROOT CAUSE :",
                      "RESULTS :", "KAIZEN SUSTENANCE :", "WHAT TO DO :", "HOW TO DO :", "FREQUENCY :",
                      "COST INCURRED FOR MAKING KAIZEN", "MATERIAL COST Rs.", "LABOUR COST Rs.", "TOTAL COST Rs.",
                      "SCOPE &amp; PLAN FOR HORIZONTAL DEPLOYMENT", "RESPONSIBILITY", "Reg. No. / Date :",
                      "Registered By :", "Manager's Sign:", "F/AFPL/QAS/48 Rev 01"]:
            self.assertIn(label, html)
        for value in ["KZ-2627-0037", "Automatic fire detection with hooter", "C-12", "EQ-9", "LT Panel", "LT Room",
                      "Utility Area", "Manual detection", "Auto suppression fitted", "Manual extinguisher",
                      "01-05-2026", "02-05-2026", "P: less breakdown", "W1.<br>Short circuit", "W3.<br>Manual response",
                      "No auto detection", "Response 5-10 s", "Check system", "PM checklist", "Monthly",
                      "1,80,000", "8,000", "1,88,000", "LT Panel 1,2", "31-10-2026", "R-55", "Kaizen Cell", "P, S"]:
            self.assertIn(value, html)
        self.assertRegex(html, r'qas-pillar is-ticked">JH<')                       # the activity pillar is marked
        team = re.search(r'<ol class="qas-team">(.*?)</ol>', html, re.S).group(1)
        self.assertEqual(re.findall(r"<li>(.*?)</li>", team), ["Roshan Chaudhari", "Raj Arnalkar", "Bablu Kumar"])
        self.assertEqual(html.count('class="qas-hd"'), 3)                          # 1 HD line + 2 blank, like the form
        self.assertIn("qas-bar is-before", html)                                    # PPM before / after chart
        self.assertNotIn("window.print();", html.split("qasPrint")[-1].split("</script>")[0].replace(
            "addEventListener('click', function () { window.print(); })", ""))     # no print window without ?print=1

    def test_print_button_and_ctrl_p(self):
        kid = self.kaizen()
        admin = self.client_for("admin")
        page = admin.get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn(f'href="/kaizen/{kid}/sheet?print=1" target="_blank"', page)  # Print sheet button
        self.assertIn('class="card mb-3 qas-block"', page)                         # the page SHOWS the sheet; Ctrl+P prints it
        self.assertIn("More details", page)                                         # portal fields with no box on the form
        self.assertNotIn("Why-why analysis and root cause", page)                   # the old separate boxes are gone
        self.assertIn("css/sheet.css", page)
        auto = admin.get(f"/kaizen/{kid}/sheet?print=1").get_data(as_text=True)
        self.assertIn("window.qasFit(); setTimeout(function () { window.print(); }", auto)

    def test_draft_minimal_and_unsafe_text(self):
        kid = self.kaizen(kaizen_no=None, status="Draft", owner_id=None, idea="<script>alert(1)</script>",
                          team_members=None, material_cost=None, labour_cost=None, pillar_id=None, before_ppm=None,
                          after_ppm=None)
        conn = self.db()
        admin_id = conn.execute("SELECT id FROM users WHERE emp_code = 'admin'").fetchone()[0]
        conn.execute("UPDATE kaizens SET created_by = ?, owner_id = ? WHERE id = ?", (admin_id, admin_id, kid))
        conn.commit()
        conn.close()
        html = self.client_for("admin").get(f"/kaizen/{kid}/sheet").get_data(as_text=True)
        self.assertIn("KAIZEN NO.: <span class=\"qas-v\">DRAFT", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)", html)
        self.assertNotIn("is-ticked", html)
        self.assertNotIn("qas-chart", html.split("RESULTS :")[1].split("KAIZEN SUSTENANCE")[0].replace("qas-chart-cell", ""))

    def test_sheet_values(self):
        row = {"pillar_name": "ET", "implemented_by": "A, B", "team_members": "b\nC", "material_cost": 100.0,
               "labour_cost": None, "cost_incurred": None, **{f"why{i}": None for i in range(1, 6)}}
        for key in ("prod_hr", "setup_min", "toolchange_min", "ppm", "cost"):
            row[f"before_{key}"] = row[f"after_{key}"] = None
        row["before_setup_min"], row["after_setup_min"] = 40.0, 10.0
        with self.app.test_request_context():
            s = sheet_view(row, [])
        self.assertEqual(s["ticked"], "E&T")                    # the portal's "ET" is the form's "E&T"
        self.assertEqual(s["team"], ["A", "B", "C"])
        self.assertEqual(s["total"], 100.0)                     # total from material + labour when not typed
        self.assertEqual(len(s["hd_rows"]), 3)
        self.assertEqual([(b["before_pct"], b["after_pct"]) for b in s["bars"]], [(100, 25)])
        row["pillar_name"] = "TPM"
        with self.app.test_request_context():
            s = sheet_view(row, [])
        self.assertIsNone(s["ticked"])
        self.assertEqual(s["other_pillar"], "TPM")              # a pillar not on the form is still printed


@unittest.skipUnless(test_voice.browser(), "No Chrome / Edge that can run headless here – browser test skipped")
class SheetBrowserTest(SheetTest):
    """In a real browser: one A4 portrait page, also with very long texts; pages fit a phone screen."""
    import test_ui
    run_page = test_ui.UiBrowserTest.run_page

    def pdf_pages(self, html):
        static = test_voice.STATIC.replace("\\", "/")
        html = re.sub(r'(href|src)="/static/([^"?]+)(\?[^"]*)?"', lambda m: f'{m.group(1)}="file:///{static}/{m.group(2)}"', html)
        page, pdf = os.path.join(self.tmp, "sheet.html"), os.path.join(self.tmp, "sheet.pdf")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(html)
        subprocess.run([test_voice.browser(), "--headless=new", "--disable-gpu", "--no-first-run",
                        "--allow-file-access-from-files", f"--user-data-dir={tempfile.mkdtemp(dir=self.tmp)}",
                        "--no-pdf-header-footer", f"--print-to-pdf={pdf}", "file:///" + page.replace("\\", "/")],
                       capture_output=True, timeout=120)
        with open(pdf, "rb") as fh:
            return len(re.findall(rb"/Type\s*/Page[^s]", fh.read()))

    def test_one_page_also_with_long_texts(self):
        admin = self.client_for("admin")
        long = "A long line of kaizen text that goes on and on to fill the box. " * 12
        for kid in (self.kaizen(), self.kaizen(kaizen_no="KZ-2627-0038", idea=long, benefit=long * 2,
                                               before_text=long, countermeasure=long, sustain_how=long)):
            self.assertEqual(self.pdf_pages(admin.get(f"/kaizen/{kid}/sheet").get_data(as_text=True)), 1)
            self.assertEqual(self.pdf_pages(admin.get(f"/kaizen/{kid}").get_data(as_text=True)), 1)   # Ctrl+P

    def test_fits_a_phone(self):
        import test_ui
        admin, kid = self.client_for("admin"), self.kaizen()
        for url in (f"/kaizen/{kid}/sheet", f"/kaizen/{kid}"):     # the sheet scrolls sideways inside its box
            R = self.run_page(admin.get(url).get_data(as_text=True), test_ui.OVERFLOW, phone=True)
            self.assertLessEqual(R["overflow"], 0, (url, R["wide"]))

    # the page tests already ran in SheetTest
    test_sheet_has_every_box_of_the_paper_form = test_print_button_and_ctrl_p = None
    test_draft_minimal_and_unsafe_text = test_sheet_values = None


if __name__ == "__main__":
    unittest.main()
