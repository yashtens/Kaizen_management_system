# -*- coding: utf-8 -*-
"""The official AAKAR logo is used on every page (sidebar, browser tab, printed sheet)."""
import os
import unittest

import test_smoke

IMG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kaizen", "static", "img")


class BrandTest(test_smoke.PortalTest):

    def test_logo_files_present(self):
        for name in ("aakar-logo.png", "aakar-emblem.png", "favicon.png", "apple-touch-icon.png",
                     "login-bg.jpg", "login-bg-small.jpg"):
            path = os.path.join(IMG, name)
            self.assertTrue(os.path.getsize(path) > 500, name)
            with open(path, "rb") as fh:
                head = fh.read(4)
            self.assertIn(head[:3], (b"\x89PN", b"\xff\xd8\xff"), name)

    def test_pages_use_the_logo(self):
        login = self.app.test_client().get("/login").get_data(as_text=True)
        self.assertIn("img/favicon.png", login)
        emp = self.client_for("E1")
        home = emp.get("/").get_data(as_text=True)
        self.assertIn("img/aakar-emblem.png", home)
        self.assertIn("img/favicon.png", home)
        emp.post("/kaizen/new", data=self.form(action="submit"))
        view = emp.get("/kaizen/1").get_data(as_text=True)
        self.assertRegex(view, r'class="qas-logo"><img src="/static/img/aakar-emblem.png')   # printed idea sheet
        for url in ("/static/img/aakar-logo.png", "/static/img/aakar-emblem.png", "/static/img/favicon.png"):
            r = emp.get(url)
            self.assertEqual(r.status_code, 200, url)
            r.close()


if __name__ == "__main__":
    unittest.main()
