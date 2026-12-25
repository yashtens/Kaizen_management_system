# -*- coding: utf-8 -*-
"""
"Copy from existing kaizen" (horizontal deployment), checked 2026-12-23 after a field report:
an Employee typing a kaizen no. in the copy box always got "not found".

The copy box now finds, in this order (the first step that finds something wins):
  1. the kaizen no. - any case, spaces / dashes do not matter      (KZ-2627-0034, kz 2627 0034)
  2. a number alone - old Excel no. or running number together       (541, 34, 0034)
  3. a part / machine name or a piece of it                           (Gear box)
One match is copied; several give a list to choose from (never a silent guess); none = "not found".
Typed numbers never match the internal database id (that used to copy the wrong kaizen).
The "Copy for HD" button on a kaizen page sends copy_id. Who may copy: permissions.can_copy -
any approved kaizen (also an Employee), plus kaizens the person may open; drafts: own only.
The rows are made up - no real data is stored in the tests.
"""
import re
import unittest

from werkzeug.security import generate_password_hash

import test_smoke

COPIED = "Details copied from {}"


class CopyTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        sup = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                           "must_change_password) VALUES ('S1', 'Core Supervisor', ?, 'employee', ?, 1, 0)",
                           (pw, self.cell)).lastrowid
        conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, supervisor_id, "
                     "must_change_password) VALUES ('W1', 'Shop Worker', ?, 'worker', ?, ?, 0)", (pw, self.cell, sup))
        e2 = conn.execute("SELECT id FROM users WHERE emp_code = 'E2'").fetchone()[0]
        w1 = conn.execute("SELECT id FROM users WHERE emp_code = 'W1'").fetchone()[0]
        rows = [  # id, kaizen_no, no_seq, legacy_no, status, part, idea, cell, owner
            (501, "KZ-2526-0007", 7, "541", "Approved", "Cylinder head HPDC-3", "Idea A", self.cell, e2),
            (541, "KZ-2526-0008", 8, None, "Approved", "Cylinder head HPDC-4", "Idea B", self.cell, e2),
            (600, "KZ-2526-0034", 34, None, "Approved", "Gear box cover", "Idea C", self.cell, e2),
            (601, "KZ-2627-0034", 34, None, "Approved", "Gear box cover LH", "Idea D", self.cell, e2),
            (602, "KZ-2627-0040", 40, None, "Submitted", "Trim die", "Idea E", self.other_cell, e2),
            (603, None, None, None, "Draft", "Draft part", "Idea G", self.cell, w1),
            (9001, "KZ-2627-0041", 41, None, "Approved", "Spare part 100% check", "Idea F", self.cell, e2),
        ]
        for kid, no, seq, legacy, status, part, idea, cell, owner in rows:
            conn.execute("INSERT INTO kaizens(id, kaizen_no, no_seq, legacy_no, status, part_machine, idea, cell_id, "
                         "owner_id, created_by, impl_date, month_key, implemented_by) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '2026-12-01', '2026-12', 'Someone')",
                         (kid, no, seq, legacy, status, part, idea, cell, owner, owner))
        conn.commit()
        conn.close()

    def copy(self, client, text=None, kid=None):
        url = f"/kaizen/new?copy_id={kid}" if kid is not None else "/kaizen/new?copy=" + text
        r = client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.get_data(as_text=True)

    def copied_id(self, page):
        m = re.search(r'name="copied_from_id" value="(\d+)"', page)
        return int(m.group(1)) if m else None

    # ---------------------------------------------------------------- typing in the copy box
    def test_kaizen_number_in_any_writing(self):
        c = self.client_for("H1")
        for typed in ("KZ-2627-0034", "kz-2627-0034", "kz 2627 0034", "KZ26270034", "%20KZ-2627-0034%20"):
            page = self.copy(c, typed)
            self.assertIn(COPIED.format("KZ-2627-0034"), page, typed)
            self.assertEqual(self.copied_id(page), 601, typed)
            self.assertIn("Idea D", page, typed)

    def test_number_alone_is_old_excel_no_or_running_no_never_the_database_id(self):
        c = self.client_for("H1")
        page = self.copy(c, "541")                     # old Excel no. 541 = KZ-2526-0007 (row id 501)
        self.assertEqual(self.copied_id(page), 501)    # not row id 541 (KZ-2526-0008)
        for typed in ("34", "0034"):                   # running no. 34 exists in two financial years
            page = self.copy(c, typed)
            self.assertIn("Several kaizens match", page, typed)
            self.assertIsNone(self.copied_id(page), typed)
            self.assertIn('href="/kaizen/new?copy_id=600"', page)
            self.assertIn('href="/kaizen/new?copy_id=601"', page)
        self.assertIn("not found", self.copy(c, "9001"))   # an internal id typed in the box finds nothing

    def test_part_name_one_or_several(self):
        c = self.client_for("H1")
        self.assertEqual(self.copied_id(self.copy(c, "HPDC-4")), 541)
        page = self.copy(c, "gear box")
        self.assertIn("Several kaizens match", page)
        self.assertIn("KZ-2526-0034", page)
        self.assertIn("KZ-2627-0034", page)
        self.assertIn('value="gear box"', page)          # the box keeps what was typed
        # % and _ are searched as typed, not as wildcards
        self.assertEqual(self.copied_id(self.copy(c, "100%25")), 9001)
        self.assertIn("not found", self.copy(c, "_"))
        self.assertIn("not found", self.copy(c, "zzz-no-such-part"))

    def test_copy_button_on_kaizen_page(self):
        c = self.client_for("H1")
        view = c.get("/kaizen/541").get_data(as_text=True)
        self.assertIn('href="/kaizen/new?copy_id=541"', view)
        self.assertEqual(self.copied_id(self.copy(c, kid=541)), 541)

    # ---------------------------------------------------------------- who may copy what
    def test_who_may_copy(self):
        worker, sup, fett_hod, admin = (self.client_for(x) for x in ("W1", "S1", "E2", "admin"))
        # approved kaizens: everybody, also the Employee login
        for c in (worker, sup, fett_hod, admin):
            self.assertEqual(self.copied_id(self.copy(c, "KZ-2526-0034")), 600)
        # a submitted kaizen of the Fettling department: its HOD (E2, who entered it) and Admin - nobody else
        self.assertEqual(self.copied_id(self.copy(fett_hod, "KZ-2627-0040")), 602)
        self.assertEqual(self.copied_id(self.copy(admin, "KZ-2627-0040")), 602)
        for c in (worker, sup, self.client_for("H1")):
            self.assertIn("not found", self.copy(c, "KZ-2627-0040"))
            self.assertIn("not found", self.copy(c, kid=602))
        # a draft: only its owner, never through the text box
        self.assertIn("not found", self.copy(admin, kid=603))
        self.assertIn("not found", self.copy(worker, "Draft part"))
        # copy-box suggestions follow the same rule; the Ctrl+K search of an Employee lists own kaizens only
        hits = worker.get("/api/kaizen-search?for=copy&q=Gear").get_json()
        self.assertEqual(sorted(h["kaizen_no"] for h in hits), ["KZ-2526-0034", "KZ-2627-0034"])
        self.assertEqual(worker.get("/api/kaizen-search?for=copy&q=Trim").get_json(), [])
        self.assertEqual(worker.get("/api/kaizen-search?q=Gear").get_json(), [])
        self.assertEqual(len(sup.get("/api/kaizen-search?q=Gear").get_json()), 2)
        # the old Excel no. is found by the suggestions too
        self.assertEqual([h["kaizen_no"] for h in admin.get("/api/kaizen-search?for=copy&q=541").get_json()],
                         ["KZ-2526-0007"])

    def test_employee_copy_keeps_own_department_and_name(self):
        worker = self.client_for("W1")
        page = self.copy(worker, "KZ-2627-0040")         # not approved, other department: not found
        self.assertIn("not found", page)
        page = self.copy(worker, "541")
        self.assertEqual(self.copied_id(page), 501)
        self.assertRegex(page, r'name="implemented_by"[^>]*value="Shop Worker"')
        # submitting the copy: department is the employee's own, the copy link is kept
        data = self.form(action="submit", copied_from_id="501", cell_id=self.other_cell, implemented_by="Shop Worker")
        self.assertEqual(worker.post("/kaizen/new", data=data).status_code, 302)
        conn = self.db()
        row = conn.execute("SELECT cell_id, copied_from_id, status FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        self.assertEqual(tuple(row), (self.cell, 501, "Submitted"))


if __name__ == "__main__":
    unittest.main()
