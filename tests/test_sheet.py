# -*- coding: utf-8 -*-
"""
Kaizen sheet (form F/AFPL/QAS/48) behaviour.

Covers the three changes asked for by the plant:
  * only Department, Part/Machine, Idea and Implementation date are compulsory,
  * Part / Machine must be CHOSEN from the master list (free text is not accepted),
  * every box of the printed sheet exists in the portal and is saved.
"""
import unittest
import test_smoke
from test_smoke import TODAY


class SheetTest(test_smoke.PortalTest):

    # ------------------------------------------------------------------ required fields
    def test_submit_with_only_the_required_boxes(self):
        """Submit works when everything optional is left blank."""
        emp = self.client_for("E1")
        r = emp.post("/kaizen/new", data={
            "cell_id": self.cell,
            "machine_id": self.machine("HPDC-1", self.cell),
            "idea": "Guide pin added to the fixture",
            "impl_date": TODAY, "implemented_by": "Shop Worker",
            "action": "submit",
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        conn = self.db()
        row = conn.execute("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        self.assertEqual(row["status"], "Submitted")
        self.assertEqual(row["part_machine"], "HPDC-1")
        self.assertIsNotNone(row["kaizen_no"])
        # the blanks really are blank, not refused
        self.assertEqual(row["pqcdsm"], "")
        self.assertIsNone(row["pillar_id"])
        self.assertIsNone(row["theme_id"])
        self.assertEqual(row["benefit"], "")

    def test_each_required_box_is_still_asked_for(self):
        emp = self.client_for("E1")
        base = {"cell_id": self.cell, "machine_id": self.machine("HPDC-1", self.cell),
                "idea": "X", "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit"}
        for field in ("cell_id", "machine_id", "idea", "impl_date", "implemented_by"):
            data = dict(base)
            data[field] = ""
            r = emp.post("/kaizen/new", data=data)
            self.assertEqual(r.status_code, 200, field)          # form shown again, not saved
            self.assertIn("is-invalid", r.get_data(as_text=True), field)
        conn = self.db()
        n = conn.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0]
        conn.close()
        self.assertEqual(n, 0)

    # ------------------------------------------------------------------ machine list only
    def test_part_machine_cannot_be_typed(self):
        """A name that is not in the master list is refused."""
        emp = self.client_for("E1")
        r = emp.post("/kaizen/new", data={
            "cell_id": self.cell, "part_machine": "Some machine I invented",
            "machine_id": "", "idea": "X", "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit"})
        self.assertEqual(r.status_code, 200)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 0)
        conn.close()

    def test_unknown_machine_id_is_refused(self):
        emp = self.client_for("E1")
        r = emp.post("/kaizen/new", data={
            "cell_id": self.cell, "machine_id": "999999", "idea": "X",
            "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit"})
        self.assertEqual(r.status_code, 200)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 0)
        conn.close()

    def test_machine_name_and_code_are_copied_onto_the_kaizen(self):
        conn = self.db()
        mid = conn.execute("INSERT INTO machines(name, code, cell_id) VALUES (?, ?, ?)",
                           ("Low pressure die casting machine", "LPDC-03", self.cell)).lastrowid
        conn.commit()
        conn.close()
        emp = self.client_for("E1")
        emp.post("/kaizen/new", data={"cell_id": self.cell, "machine_id": mid, "idea": "X",
                                      "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit"})
        conn = self.db()
        row = conn.execute("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        self.assertEqual(row["part_machine"], "Low pressure die casting machine")
        self.assertEqual(row["equipment_no"], "LPDC-03")        # filled in from the list

    def test_form_shows_the_machine_dropdown_and_no_text_box(self):
        emp = self.client_for("E1")
        self.machine("Fixture bench-9", self.cell)
        html = emp.get("/kaizen/new").get_data(as_text=True)
        self.assertIn('name="machine_id"', html)
        self.assertIn("Fixture bench-9", html)
        self.assertNotIn('name="part_machine"', html)

    # ------------------------------------------------------------------ the sheet boxes
    SHEET = {
        "circle_no": "KK-02", "equipment_name": "LPDC machine", "cell_no": "7",
        "cell_name_text": "LT Room", "operation": "Utility area", "loss_no": "4",
        "kaizen_type": "Before / After", "countermeasure": "Auto suppression system fitted",
        "bench_mark": "Manual fire fighting", "target_text": "Zero fire loss",
        "results_text": "Response in 5-10 seconds",
        "why1": "Panel caught fire", "why2": "Loose termination", "why3": "No thermography",
        "why4": "Not in the checklist", "why5": "Checklist never reviewed",
        "root_cause": "Preventive maintenance checklist was never reviewed",
        "sustain_what": "Check the system works", "sustain_how": "Add to PM checklist",
        "sustain_frequency": "Monthly",
    }

    def test_every_sheet_box_is_saved_and_shown(self):
        emp = self.client_for("E1")
        data = dict(self.SHEET)
        data.update({"cell_id": self.cell, "machine_id": self.machine("LT Panel-1", self.cell),
                     "idea": "Auto fire suppression in the LT panel", "impl_date": TODAY, "implemented_by": "Shop Worker",
                     "kaizen_start": "2026-01-05", "kaizen_finish": "2026-02-10",
                     "material_cost": "45000", "labour_cost": "5000", "action": "submit"})
        r = emp.post("/kaizen/new", data=data, follow_redirects=True)
        self.assertEqual(r.status_code, 200)

        conn = self.db()
        row = conn.execute("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        for key, value in self.SHEET.items():
            self.assertEqual(row[key], value, key)
        self.assertEqual(row["kaizen_start"], "2026-01-05")
        self.assertEqual(row["kaizen_finish"], "2026-02-10")
        self.assertEqual(row["cost_incurred"], 50000)          # material + labour, added up

        html = emp.get(f"/kaizen/{row['id']}").get_data(as_text=True)
        for value in ("Auto suppression system fitted", "Loose termination",
                      "Preventive maintenance checklist was never reviewed", "Monthly",
                      "Response in 5-10 seconds"):
            self.assertIn(value, html)

    def test_finished_date_before_start_is_refused(self):
        emp = self.client_for("E1")
        r = emp.post("/kaizen/new", data={
            "cell_id": self.cell, "machine_id": self.machine("HPDC-1", self.cell), "idea": "X",
            "impl_date": TODAY, "implemented_by": "Shop Worker", "kaizen_start": "2026-03-10", "kaizen_finish": "2026-03-01",
            "action": "submit"})
        self.assertEqual(r.status_code, 200)
        conn = self.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 0)
        conn.close()

    # ------------------------------------------------------------------ HD plan rows
    def test_horizontal_deployment_rows(self):
        emp = self.client_for("E1")
        r = emp.post("/kaizen/new", data={
            "cell_id": self.cell, "machine_id": self.machine("HPDC-1", self.cell),
            "idea": "X", "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit",
            "hd_equipment_0": "LPDC-1 to 8", "hd_target_0": "Oct 2026",
            "hd_resp_0": "Maintenance", "hd_status_0": "Planned",
            "hd_equipment_1": "HPDC-1 to 4", "hd_status_1": "Done",
            "hd_equipment_2": "", "hd_status_2": "Nonsense",      # blank row + bad status
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)

        conn = self.db()
        kid = conn.execute("SELECT id FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()[0]
        rows = conn.execute("SELECT * FROM hd_plan WHERE kaizen_id = ? ORDER BY sort_order",
                            (kid,)).fetchall()
        conn.close()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["equipment"], "LPDC-1 to 8")
        self.assertEqual(rows[0]["status"], "Planned")
        self.assertEqual(rows[1]["status"], "Done")
        self.assertIn("LPDC-1 to 8", emp.get(f"/kaizen/{kid}").get_data(as_text=True))

    def test_hd_rows_are_replaced_on_edit(self):
        emp = self.client_for("E1")
        mid = self.machine("HPDC-1", self.cell)
        emp.post("/kaizen/new", data={"cell_id": self.cell, "machine_id": mid, "idea": "X",
                                      "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "draft",
                                      "hd_equipment_0": "First row"})
        conn = self.db()
        kid = conn.execute("SELECT id FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.close()
        emp.post(f"/kaizen/{kid}/edit", data={"cell_id": self.cell, "machine_id": mid, "idea": "X",
                                              "impl_date": TODAY, "implemented_by": "Shop Worker", "action": "submit",
                                              "hd_equipment_0": "Second row"})
        conn = self.db()
        rows = conn.execute("SELECT equipment FROM hd_plan WHERE kaizen_id = ?", (kid,)).fetchall()
        conn.close()
        self.assertEqual([r["equipment"] for r in rows], ["Second row"])

    # ------------------------------------------------------------------ Settings master list
    def test_coordinator_can_manage_the_machine_list(self):
        co = self.client_for("C1")
        page = co.get("/settings/masters/machines")
        self.assertEqual(page.status_code, 200)

        co.post("/settings/masters/machines",
                data={"op": "add", "name": "Shot blasting-2", "code": "SB-02",
                      "cell_id": self.cell, "csrf_token": "x"}, follow_redirects=True)
        conn = self.db()
        row = conn.execute("SELECT * FROM machines WHERE name = 'Shot blasting-2'").fetchone()
        conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["code"], "SB-02")
        self.assertEqual(row["cell_id"], self.cell)

        # the new name is now offered on the kaizen form
        self.assertIn("Shot blasting-2", co.get("/kaizen/new").get_data(as_text=True))

    def test_bulk_add_of_machine_names(self):
        co = self.client_for("C1")
        co.post("/settings/masters/machines",
                data={"op": "bulk", "names": "Trim press-1\nTrim press-2\nTrim press-1\n   \n",
                      "cell_id": self.cell, "csrf_token": "x"}, follow_redirects=True)
        conn = self.db()
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM machines WHERE name LIKE 'Trim press%' ORDER BY name")]
        conn.close()
        self.assertEqual(names, ["Trim press-1", "Trim press-2"])    # duplicate skipped

    def test_employee_cannot_open_the_machine_list(self):
        emp = self.client_for("E1")
        self.assertEqual(emp.get("/settings/masters/machines").status_code, 403)

    def test_deactivated_machine_disappears_from_the_form(self):
        conn = self.db()
        conn.execute("INSERT INTO machines(name, active) VALUES ('Old press-9', 0)")
        conn.commit()
        conn.close()
        emp = self.client_for("E1")
        self.assertNotIn("Old press-9", emp.get("/kaizen/new").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
