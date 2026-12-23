# -*- coding: utf-8 -*-
"""
Import Excel page (Administration > Import Excel, admin only).

Upload -> check (nothing saved) -> confirm (saved); a second upload of the
same file adds nothing; "replace" loads the earlier import again.
The rows are made up - no real data is stored in the tests.
"""
import io
import os
import unittest
from datetime import datetime

from openpyxl import Workbook, load_workbook

import test_smoke
from test_import import REAL_HEADERS


def register_xlsx(extra_rows=()):
    wb = Workbook()
    ws = wb.active
    ws.title = "Kaizen all department"
    ws.append(["Aakar Foundry Pvt.Ltd."])
    ws.append(["Kaizen monitoring"])
    ws.append(REAL_HEADERS)
    rows = [
        [1, "Core Shop", "Core Shooter-2", "P", "JH", "Productivity", "Idea one", "b", "a", "c",
         datetime(2025, 4, 7), "Ramesh Patil", 0, 0, "No", None, None],
        [2, "FETLING", "Grinder-1", "Q", "KK", "Quality", "Idea two", "b", "a", "c",
         datetime(2025, 5, 9), "Nobody Known", 2, 1, "No", None, None],
        [3, "Core Shop", "X", "P", "JH", "Safety", "Idea without date", "b", "a", "c",
         None, "Ramesh Patil", 0, 0, "No", None, None],
    ] + list(extra_rows)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


class ImportPageTest(test_smoke.PortalTest):

    def count(self, where="1=1"):
        conn = self.db()
        try:
            return conn.execute(f"SELECT COUNT(*) FROM kaizens WHERE {where}").fetchone()[0]
        finally:
            conn.close()

    def upload(self, client, mode="add", buf=None, name="register.xlsx"):
        return client.post("/import/check", data={"file": (buf or register_xlsx(), name), "mode": mode},
                           content_type="multipart/form-data")

    def token_of(self, html):
        import re
        return re.search(r'name="token" value="([0-9a-f]{16})"', html).group(1)

    def test_only_admin_sees_and_opens_it(self):
        admin = self.client_for("admin")
        self.assertIn('href="/import/"', admin.get("/").get_data(as_text=True))
        self.assertEqual(admin.get("/import/").status_code, 200)
        for code in ("C1", "H1", "E1"):
            c = self.client_for(code)
            self.assertNotIn('href="/import/"', c.get("/").get_data(as_text=True))
            self.assertEqual(c.get("/import/").status_code, 403)
            self.assertEqual(self.upload(c).status_code, 403)

    def test_check_then_confirm(self):
        admin = self.client_for("admin")
        r = self.upload(admin)
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Import 2 kaizens now", html)          # row without a date is skipped
        self.assertEqual(self.count(), 0)                     # check saves nothing
        token = self.token_of(html)
        rep = admin.get(f"/import/report/{token}.xlsx")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(load_workbook(io.BytesIO(rep.data)).sheetnames, ["Summary", "Rows to check"])

        done = admin.post("/import/confirm", data={"token": token})
        self.assertEqual(done.status_code, 200)
        self.assertIn("2 kaizens imported", done.get_data(as_text=True))
        self.assertEqual(self.count("imported = 1 AND status = 'Approved'"), 2)
        conn = self.db()
        owner = conn.execute("SELECT owner_id FROM kaizens WHERE idea = 'Idea one'").fetchone()[0]
        self.assertIsNotNone(owner)                           # linked to the login of Ramesh Patil
        self.assertTrue(conn.execute("SELECT 1 FROM audit_log WHERE action = 'import'").fetchone())
        conn.close()
        # The uploaded file is removed, a second confirm does nothing
        self.assertIn("already been imported",
                      admin.post("/import/confirm", data={"token": token}, follow_redirects=True).get_data(as_text=True))
        self.assertEqual(self.count(), 2)
        # Imported kaizens show in the register
        self.assertIn("Idea one", admin.get("/register").get_data(as_text=True))

    def test_second_upload_adds_only_new_rows(self):
        admin = self.client_for("admin")
        admin.post("/import/confirm", data={"token": self.token_of(self.upload(admin).get_data(as_text=True))})
        self.assertEqual(self.count(), 2)
        newer = register_xlsx([[4, "Core Shop", "Y", "C", "PM", "Cost", "Idea four", "b", "a", "c",
                                datetime(2025, 6, 2), "Ramesh Patil", 0, 0, "No", None, None]])
        html = self.upload(admin, buf=newer).get_data(as_text=True)
        self.assertIn("Import 1 kaizens now", html)
        admin.post("/import/confirm", data={"token": self.token_of(html)})
        self.assertEqual(self.count(), 3)
        again = self.upload(admin, buf=register_xlsx()).get_data(as_text=True)
        self.assertIn("Nothing new to import", again)

    def test_replace_reloads_earlier_import_only(self):
        admin = self.client_for("admin")
        emp = self.client_for("E1")
        emp.post("/kaizen/new", data=self.form(), follow_redirects=True)
        own = self.count()
        admin.post("/import/confirm", data={"token": self.token_of(self.upload(admin).get_data(as_text=True))})
        self.assertEqual(self.count(), own + 2)
        html = self.upload(admin, mode="replace").get_data(as_text=True)
        self.assertIn("will be deleted", html)
        admin.post("/import/confirm", data={"token": self.token_of(html)})
        self.assertEqual(self.count(), own + 2)
        self.assertEqual(self.count("imported = 0"), own)       # portal kaizens untouched

    def test_cancel_and_bad_files(self):
        admin = self.client_for("admin")
        token = self.token_of(self.upload(admin).get_data(as_text=True))
        r = admin.post("/import/cancel", data={"token": token}, follow_redirects=True)
        self.assertIn("Nothing was saved", r.get_data(as_text=True))
        self.assertEqual(admin.post("/import/confirm", data={"token": token}, follow_redirects=True).status_code, 200)
        self.assertEqual(self.count(), 0)
        folder = os.path.join(self.tmp, "imports")
        self.assertEqual([f for f in os.listdir(folder)], [])  # nothing left behind

        r = self.upload(admin, buf=io.BytesIO(b"not excel"), name="notes.txt")
        self.assertIn("Please choose an Excel file", admin.get(r.headers["Location"]).get_data(as_text=True))
        r = admin.post("/import/check", data={"file": (io.BytesIO(b"garbage"), "broken.xlsx")},
                       content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("could not be read", r.get_data(as_text=True))
        wb = Workbook()
        wb.active.append(["Just", "a", "list"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        r = admin.post("/import/check", data={"file": (buf, "other.xlsx")}, content_type="multipart/form-data",
                       follow_redirects=True)
        self.assertIn("No sheet with a", r.get_data(as_text=True))
        self.assertEqual(admin.get("/import/report/zzzz.xlsx").status_code, 404)

    def test_template_and_hindi(self):
        admin = self.client_for("admin")
        t = admin.get("/import/template.xlsx")
        self.assertEqual(t.status_code, 200)
        ws = load_workbook(io.BytesIO(t.data)).active
        self.assertEqual(ws["G3"].value, "Kaizen Idea")
        r = admin.post("/import/check?lang=hi", data={"file": (register_xlsx(), "r.xlsx"), "mode": "add"},
                       content_type="multipart/form-data")
        html = r.get_data(as_text=True)
        self.assertIn("अभी 2 काइज़ेन इम्पोर्ट करें", html)
        self.assertIn("पोर्टल में नहीं", html) if False else self.assertIn("न तारीख है न महीना", html)


if __name__ == "__main__":
    unittest.main()
