# -*- coding: utf-8 -*-
"""
Attack tests, as a tester would try them (added 2026-12-23):

- open redirect      : "next" / "back" addresses that point to another website
- script injection   : <script> and <img onerror> typed into every text box and name, then every page read
- forged form fields : status / owner / role / department sent by hand in the form
- uploads            : a text or web page as "photo", a small file claiming a gigantic picture
- SQL injection      : quotes and SQL in every search and filter box
- path tricks        : ../ in photo and static addresses
- caching            : pages after login are never stored; photos never in a shared cache;
                       styles and scripts kept a year with a version in the link
- session            : a role change applies at the next click
The rows are made up - no real data is stored in the tests.
"""
import io
import re
import struct
import unittest
import zlib

from PIL import Image
from werkzeug.security import generate_password_hash

import test_smoke

XSS = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
RAW_XSS = re.compile(r"<script>alert|<img src=x onerror", re.IGNORECASE)


def png_header_only(width, height):
    """A tiny but valid-looking PNG that CLAIMS width x height pixels (a 'decompression bomb' header)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" * 64))
            + chunk(b"IEND", b""))


class SecurityTest(test_smoke.PortalTest):

    def setUp(self):
        super().setUp()
        conn = self.db()
        pw = generate_password_hash("pass123")
        s1 = conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, can_download, "
                          "must_change_password) VALUES ('S1', 'Core Supervisor', ?, 'employee', ?, 1, 0)",
                          (pw, self.cell)).lastrowid
        conn.execute("INSERT INTO users(emp_code, name, password_hash, role, cell_id, supervisor_id, "
                     "must_change_password) VALUES ('W1', 'Shop Worker', ?, 'worker', ?, ?, 0)", (pw, self.cell, s1))
        conn.commit()
        conn.close()

    def one(self, sql, args=()):
        conn = self.db()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            conn.close()

    # ---------------------------------------------------------------- open redirect
    def test_no_redirect_to_another_website(self):
        # (an ENCODED tab like /%09/x is a normal path of this site for a browser - only real tabs are a trick)
        bad = ["//evil.example", "/\\evil.example", "/\\/evil.example", "https://evil.example", "/\t/evil.example",
               " //evil.example", "javascript:alert(1)", "/\r\n/evil.example"]
        for target in bad:
            c = self.app.test_client()
            r = c.post("/login?next=" + target.replace("%", "%25").replace("\t", "%09").replace("\r", "%0D")
                       .replace("\n", "%0A").replace("\\", "%5C"), data={"emp_code": "H1", "password": "pass123"})
            self.assertEqual(r.status_code, 302, target)
            self.assertEqual(r.headers["Location"], "/", f"login next={target!r} -> {r.headers['Location']}")
            r = c.get("/language", query_string={"lang": "hi", "next": target})
            self.assertEqual(r.headers["Location"], "/", f"language next={target!r}")
        # a normal address of the portal still works
        c = self.app.test_client()
        r = c.post("/login?next=/register%3Fstatus%3DApproved", data={"emp_code": "H1", "password": "pass123"})
        self.assertEqual(r.headers["Location"], "/register?status=Approved")
        # "back" after an approval and "next" after a delete use the same check
        e1 = self.client_for("E1")
        e1.post("/kaizen/new", data=self.form(action="draft"))
        draft = self.one("SELECT MAX(id) FROM kaizens")[0]
        r = e1.post(f"/kaizen/{draft}/delete", data={"next": "/\\evil.example"})
        self.assertEqual(r.headers["Location"], "/my")
        e1.post("/kaizen/new", data=self.form(action="submit"))
        kid = self.one("SELECT MAX(id) FROM kaizens")[0]
        r = self.client_for("H1").post(f"/approvals/{kid}/approve", data={"back": "//evil.example"})
        self.assertEqual(r.headers["Location"], "/approvals/")

    # ---------------------------------------------------------------- script injection
    def test_typed_scripts_are_shown_as_text_everywhere(self):
        admin, h1, s1, w1 = (self.client_for(x) for x in ("admin", "H1", "S1", "W1"))
        # names an attacker could type: department, part/machine, employee name, kaizen texts, remarks
        admin.post("/settings/masters/cells", data={"op": "add", "name": "Evil " + XSS})
        admin.post("/settings/masters/machines", data={"op": "add", "name": "Machine " + XSS})
        s1.post("/team/new", data={"emp_code": "W9", "name": "Bad " + XSS, "password": "pass123"})
        mid = self.one("SELECT id FROM machines WHERE name LIKE 'Machine %'")[0]
        w1.post("/kaizen/new", data=self.form(action="submit", machine_id=mid, idea=XSS, before_text=XSS,
                                              after_text=XSS, benefit=XSS, implemented_by=XSS, team_members=XSS,
                                              countermeasure=XSS, root_cause=XSS))
        kid = self.one("SELECT MAX(id) FROM kaizens")[0]
        self.assertIn("<script>", self.one("SELECT idea FROM kaizens WHERE id = ?", (kid,))[0])   # stored as typed
        h1.post(f"/approvals/{kid}/return", data={"remarks": XSS})
        w1.post(f"/kaizen/{kid}/edit", data=self.form(action="submit", machine_id=mid, idea=XSS, implemented_by=XSS,
                                                      row_version=self.one("SELECT row_version FROM kaizens "
                                                                           "WHERE id = ?", (kid,))[0]))
        h1.post(f"/approvals/{kid}/approve", data={"remarks": XSS})
        admin.post(f"/approvals/{kid}/approve", data={"remarks": XSS})
        w1.post(f"/kaizen/{kid}/correction", data={"request_text": XSS})
        pages = {
            w1: ["/", "/my", f"/kaizen/{kid}", "/kaizen/new", f"/kaizen/{kid}/correction"],
            s1: ["/", "/team/", f"/kaizen/{kid}", "/register", "/dashboard", "/reports/"],
            h1: ["/", "/approvals/", "/register?status=all", f"/kaizen/{kid}", f"/kaizen/{kid}/edit"],
            admin: ["/", "/approvals/", "/approvals/?tab=corrections", "/register?status=all", "/dashboard",
                    "/settings/users", "/settings/masters/cells", "/settings/masters/machines", "/audit",
                    f"/kaizen/{kid}", f"/kaizen/{kid}/edit"],
        }
        for client, urls in pages.items():
            for url in urls:
                html = client.get(url).get_data(as_text=True)
                self.assertIsNone(RAW_XSS.search(html), f"unescaped script on {url}")
        # JSON answers are data, not HTML (the browser scripts escape them - checked in the browser test)
        for url in ("/dashboard/data", "/api/kaizen-search?q=Evil", "/api/kaizen-search?for=copy&q=alert"):
            r = admin.get(url)
            self.assertTrue(r.is_json, url)

    # ---------------------------------------------------------------- forged form fields
    def test_hand_made_form_fields_are_ignored(self):
        w1 = self.client_for("W1")
        forged = dict(status="Approved", owner_id="1", created_by="1", approved_by="1", approved_at="2026-01-01",
                      hod_approved_by="1", hod_approved_at="2026-01-01", kaizen_no="KZ-0000-9999", imported="1",
                      row_version="77", cell_id=self.other_cell)
        w1.post("/kaizen/new", data=self.form(action="submit", **forged))
        k = self.one("SELECT * FROM kaizens ORDER BY id DESC LIMIT 1")
        me = self.one("SELECT id FROM users WHERE emp_code = 'W1'")[0]
        self.assertEqual((k["status"], k["owner_id"], k["created_by"], k["approved_by"], k["hod_approved_at"],
                          k["imported"], k["row_version"], k["cell_id"]),
                         ("Submitted", me, me, None, None, 0, 0, self.cell))
        self.assertNotEqual(k["kaizen_no"], "KZ-0000-9999")
        # a Supervisor giving a login cannot pick its role, department, supervisor or download right
        s1 = self.client_for("S1")
        s1.post("/team/new", data={"emp_code": "W7", "name": "Forged", "password": "pass123", "role": "admin",
                                   "cell_id": self.other_cell, "supervisor_id": "1", "can_download": "1",
                                   "must_change_password": "0"})
        u = self.one("SELECT role, cell_id, supervisor_id, can_download, must_change_password FROM users "
                     "WHERE emp_code = 'W7'")
        self.assertEqual(tuple(u), ("worker", self.cell, self.one("SELECT id FROM users WHERE emp_code='S1'")[0], 0, 1))
        # a HOD cannot give themself plant-wide rights through the password page
        h1 = self.client_for("H1")
        h1.post("/change-password", data={"current_password": "pass123", "new_password": "newpass1",
                                          "confirm_password": "newpass1", "role": "admin"})
        self.assertEqual(self.one("SELECT role FROM users WHERE emp_code = 'H1'")[0], "hod")

    # ---------------------------------------------------------------- uploads
    def test_only_real_photos_are_accepted(self):
        e1 = self.client_for("E1")
        attacks = [
            (b"<html><script>alert(1)</script></html>", "photo.jpg"),          # web page named .jpg
            (b"MZ\x90\x00" + b"\x00" * 200, "photo.png"),                       # a program
            (png_header_only(30000, 30000), "bomb.png"),                        # 900 megapixels claimed
        ]
        before = self.one("SELECT COUNT(*) FROM kaizens")[0]
        for data, name in attacks:
            form = self.form(action="submit")
            form["before_photo"] = (io.BytesIO(data), name)
            r = e1.post("/kaizen/new", data=form, content_type="multipart/form-data")
            self.assertEqual(r.status_code, 200, name)
            self.assertIn("not a valid photo", r.get_data(as_text=True), name)
        self.assertEqual(self.one("SELECT COUNT(*) FROM kaizens")[0], before)
        # a real photo is stored as a fresh JPEG with a random name (nothing of the upload is kept as is)
        buf = io.BytesIO()
        Image.new("RGB", (4000, 3000), "blue").save(buf, "JPEG")
        buf.seek(0)
        form = self.form(action="submit")
        form["before_photo"] = (buf, "../../evil name.jpg")
        self.assertEqual(e1.post("/kaizen/new", data=form, content_type="multipart/form-data").status_code, 302)
        name = self.one("SELECT before_photo FROM kaizens ORDER BY id DESC LIMIT 1")[0]
        self.assertRegex(name, r"^[0-9a-f]{32}\.jpg$")
        r = e1.get(f"/photo/{name}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Image.open(io.BytesIO(r.data)).size, (1600, 1200))    # resized on the server
        self.assertIn("private", r.headers["Cache-Control"])
        self.assertNotIn("public", r.headers["Cache-Control"])

    # ---------------------------------------------------------------- SQL injection
    def test_sql_in_search_and_filters_is_just_text(self):
        admin = self.client_for("admin")
        self.client_for("E1").post("/kaizen/new", data=self.form(action="submit"))
        probes = ["' OR 1=1 --", "\" OR \"1\"=\"1", "%' OR '%'='", "1; DROP TABLE kaizens; --", "') UNION SELECT "
                  "password_hash, emp_code, name, role FROM users --", "%", "_"]
        for p in probes:
            self.assertEqual(admin.get("/api/kaizen-search", query_string={"q": p}).get_json(), [], p)
            for url, key in (("/register", "q"), ("/settings/users", "q"), ("/audit", "q"), ("/register", "sort"),
                             ("/register", "cell"), ("/dashboard/data", "cell"), ("/register", "month"),
                             ("/kaizen/new", "copy"), ("/api/parts", "q")):
                r = admin.get(url, query_string={key: p, "status": "all"})
                self.assertLess(r.status_code, 500, f"{url}?{key}={p}")
                self.assertNotIn("pbkdf2", r.get_data(as_text=True).lower(), f"{url}?{key}={p}")
                self.assertNotIn("scrypt:", r.get_data(as_text=True).lower(), f"{url}?{key}={p}")
        self.assertEqual(self.one("SELECT COUNT(*) FROM kaizens")[0], 1)          # table still there

    # ---------------------------------------------------------------- path tricks
    def test_no_files_outside_the_photo_and_static_folders(self):
        c = self.client_for("admin")
        for url in ("/photo/..%2f..%2finstance%2fkaizen.db", "/photo/../config.py", "/photo/%2e%2e%2fkaizen.db",
                    "/static/../config.py", "/static/..%2f..%2fconfig.py", "/static/%2e%2e/%2e%2e/run.py",
                    "/import/report/..%2f..%2fkaizen.xlsx"):
            r = c.get(url)
            self.assertIn(r.status_code, (403, 404), url)
            self.assertNotIn(b"SECRET", r.data)
            self.assertNotIn(b"SQLite format", r.data)

    # ---------------------------------------------------------------- caching
    def test_pages_after_login_are_never_stored(self):
        c = self.client_for("H1")
        for url in ("/", "/my", "/register", "/dashboard/data", "/api/kaizen-search?q=ab", "/approvals/"):
            self.assertEqual(c.get(url).headers.get("Cache-Control"), "no-store", url)
        # the login page before logging in may be kept (no personal data)
        self.assertNotEqual(self.app.test_client().get("/login").headers.get("Cache-Control"), "no-store")

    def test_static_files_carry_a_version_and_are_kept_a_year(self):
        html = self.client_for("H1").get("/").get_data(as_text=True)
        links = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
        self.assertTrue(links)
        for link in links:
            self.assertRegex(link, r"\?v=[0-9a-f]+$", link)
        r = self.app.test_client().get(links[0])
        self.assertEqual(r.status_code, 200)
        cc = r.headers["Cache-Control"]
        self.assertIn("max-age=31536000", cc)
        self.assertIn("immutable", cc)
        # without a version the browser must check again (a changed file is never stuck in the cache)
        self.assertNotIn("max-age=31536000", self.app.test_client().get("/static/css/app.css").headers
                         .get("Cache-Control", ""))

    # ---------------------------------------------------------------- session
    def test_role_change_applies_at_the_next_click(self):
        s1 = self.client_for("S1")
        self.assertEqual(s1.get("/team/").status_code, 200)
        conn = self.db()
        conn.execute("UPDATE users SET role = 'worker', supervisor_id = NULL WHERE emp_code = 'S1'")
        conn.commit()
        conn.close()
        self.assertEqual(s1.get("/team/").status_code, 403)              # no Supervisor rights any more
        self.assertEqual(s1.get("/register").status_code, 403)           # and now an Employee's limits apply

    def test_unusual_http_methods(self):
        c = self.client_for("admin")
        self.assertEqual(c.open("/", method="TRACE").status_code, 405)
        self.assertEqual(c.put("/kaizen/new").status_code, 405)
        self.assertEqual(c.delete("/kaizen/1").status_code, 405)


if __name__ == "__main__":
    unittest.main()
