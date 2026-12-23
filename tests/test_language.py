"""
Checks the English / Hindi language feature:
the choice made at login, that it is kept, and that every page still opens.

Run:  venv\\Scripts\\python -m unittest discover -s tests -v
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from werkzeug.security import generate_password_hash  # noqa: E402

from kaizen import create_app  # noqa: E402
from kaizen.db import connect  # noqa: E402
from kaizen.i18n import JS_KEYS, LANGUAGES, load  # noqa: E402

TODAY = date.today().isoformat()

# Pages every logged-in manager can open (used to prove nothing breaks in Hindi)
PAGES = ["/", "/my", "/kaizen/new", "/register", "/dashboard", "/dashboard/data", "/approvals/",
         "/reports/", "/settings/", "/settings/masters/cells", "/settings/masters/pillars",
         "/settings/masters/themes", "/settings/masters/machines", "/settings/targets", "/settings/users",
         "/settings/users/new", "/settings/users/import", "/settings/signups",
         "/settings/password-requests", "/settings/language", "/audit", "/change-password", "/import/"]


class LanguageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = create_app({
            "TESTING": True, "CSRF_DISABLED": True, "SECRET_KEY": "test",
            "DATABASE": os.path.join(self.tmp, "t.db"), "UPLOAD_FOLDER": os.path.join(self.tmp, "up"),
        })
        conn = connect(self.app.config["DATABASE"])
        conn.execute("UPDATE users SET password_hash = ?, must_change_password = 0 WHERE emp_code = 'admin'",
                     (generate_password_hash("pass123"),))
        conn.commit()
        conn.close()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self, lang=None):
        c = self.app.test_client()
        data = {"emp_code": "admin", "password": "pass123"}
        if lang:
            data["lang"] = lang
        r = c.post("/login", data=data)
        self.assertEqual(r.status_code, 302)
        return c

    def text(self, client, url):
        r = client.get(url)
        self.assertEqual(r.status_code, 200, f"{url} returned {r.status_code}")
        return r.get_data(as_text=True)

    # ------------------------------------------------------------------ tests
    def test_translation_file_is_complete_for_the_browser(self):
        """Every text the browser scripts ask for must exist in Hindi."""
        hi = load("hi")
        missing = [k for k in JS_KEYS if not hi.get(k, "").strip()]
        self.assertEqual(missing, [], f"no Hindi for: {missing}")

    def test_login_page_offers_both_languages(self):
        c = self.app.test_client()
        html = self.text(c, "/login")
        for info in LANGUAGES.values():
            self.assertIn(info["native"], html)
        self.assertIn('name="lang"', html)

    def test_login_page_switches_language(self):
        c = self.app.test_client()
        self.assertIn("Employee code", self.text(c, "/login?lang=en"))
        hindi = self.text(c, "/login?lang=hi")
        self.assertIn("कर्मचारी कोड", hindi)
        self.assertIn('lang="hi"', hindi)

    def test_language_chosen_at_login_applies_to_the_whole_site(self):
        c = self.login("hi")
        self.assertIn("मेरे काइज़ेन", self.text(c, "/"))            # sidebar
        self.assertIn("काइज़ेन रजिस्टर", self.text(c, "/register"))
        self.assertIn("काइज़ेन डैशबोर्ड", self.text(c, "/dashboard"))
        self.assertIn("अनुमोदन सूची", self.text(c, "/approvals/"))
        self.assertIn("काइज़ेन", self.text(c, "/kaizen/new"))

    def test_every_page_opens_in_both_languages(self):
        c = self.login("hi")
        for lang in ("hi", "en"):
            c.get("/language?lang=" + lang)
            for page in PAGES:
                r = c.get(page)
                self.assertEqual(r.status_code, 200, f"{page} in {lang} returned {r.status_code}")

    def test_choice_is_saved_on_the_account_and_survives_logout(self):
        c = self.login("hi")
        conn = connect(self.app.config["DATABASE"])
        self.assertEqual(conn.execute("SELECT lang FROM users WHERE emp_code='admin'").fetchone()[0], "hi")
        conn.close()
        c.get("/logout")
        self.assertIn("कर्मचारी कोड", self.text(c, "/login"))        # login page stays Hindi
        c2 = self.app.test_client()                                  # a different PC, no choice made
        c2.post("/login", data={"emp_code": "admin", "password": "pass123"})
        self.assertIn("मेरे काइज़ेन", self.text(c2, "/"))

    def test_menu_switch_changes_language_and_is_remembered(self):
        c = self.login("hi")
        c.get("/language?lang=en&next=/")
        html = self.text(c, "/")
        self.assertIn("My Kaizens", html)
        self.assertNotIn("मेरे काइज़ेन", html)
        conn = connect(self.app.config["DATABASE"])
        self.assertEqual(conn.execute("SELECT lang FROM users WHERE emp_code='admin'").fetchone()[0], "en")
        conn.close()

    def test_default_language_in_settings_applies_to_new_visitors(self):
        c = self.login("en")
        r = c.post("/settings/language", data={"default_language": "hi"}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        fresh = self.app.test_client()
        self.assertIn("कर्मचारी कोड", self.text(fresh, "/login"))

    def test_messages_and_errors_are_translated(self):
        c = self.login("hi")
        r = c.post("/kaizen/new", data={"action": "submit", "impl_date": TODAY}, follow_redirects=True)
        self.assertIn("लाल रंग", r.get_data(as_text=True))           # "fields marked in red"
        r = c.get("/kaizen/999999")
        self.assertEqual(r.status_code, 404)
        self.assertIn("नहीं मिला", r.get_data(as_text=True))          # "Not found"

    def test_dashboard_data_labels_follow_the_language(self):
        c = self.login("hi")
        data = c.get("/dashboard/data").get_json()
        self.assertEqual(data["charts"]["target"]["series"][0]["name"], "काइज़ेन")
        c.get("/language?lang=en")
        data = c.get("/dashboard/data").get_json()
        self.assertEqual(data["charts"]["target"]["series"][0]["name"], "Kaizens")

    def test_a_bad_language_code_is_ignored(self):
        c = self.login("hi")
        c.get("/language?lang=zz")
        self.assertIn("मेरे काइज़ेन", self.text(c, "/"))              # unchanged, no crash


if __name__ == "__main__":
    unittest.main()
