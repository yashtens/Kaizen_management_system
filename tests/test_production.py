# -*- coding: utf-8 -*-
"""
Production settings: what the user sees when something unexpected goes wrong,
that the error is written to the log file for IT, and the start-up settings of run.py.
"""
import os
import re
import shutil
import sys
import sqlite3
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kaizen import create_app  # noqa: E402


class ProductionTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # Not TESTING: exactly like the live server (errors handled, log file written)
        self.app = create_app({"SECRET_KEY": "p", "DATABASE": os.path.join(self.tmp, "p.db"),
                               "UPLOAD_FOLDER": os.path.join(self.tmp, "up")})

        @self.app.route("/_boom")
        def boom():
            raise ValueError("test failure 123")

        @self.app.route("/_locked")
        def locked():
            raise sqlite3.OperationalError("database is locked")

        self.client = self.app.test_client()

    def tearDown(self):
        for h in list(self.app.logger.handlers):
            h.close()
            self.app.logger.removeHandler(h)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unexpected_error_is_friendly_and_logged(self):
        r = self.client.get("/_boom")
        self.assertEqual(r.status_code, 500)
        html = r.get_data(as_text=True)
        self.assertIn("Something went wrong", html)
        self.assertNotIn("Traceback", html)               # no program details shown to users
        self.assertNotIn("test failure 123", html)
        for h in self.app.logger.handlers:
            h.flush()
        with open(os.path.join(self.tmp, "logs", "portal.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertIn("/_boom", log)
        self.assertIn("test failure 123", log)

    def test_busy_database_message(self):
        r = self.client.get("/_locked")
        self.assertEqual(r.status_code, 503)
        self.assertIn("busy", r.get_data(as_text=True))

    def test_database_settings_for_many_users(self):
        with self.app.app_context():
            from kaizen.db import get_db
            conn = get_db()
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")   # read while others save
            self.assertGreaterEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 10000)  # wait, not fail
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_run_py_uses_production_server(self):
        with open(os.path.join(ROOT, "run.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("from waitress import serve", src)
        threads = int(re.search(r"threads=(\d+)", src).group(1))
        self.assertGreaterEqual(threads, 8)
        self.assertFalse(self.app.debug)

    def test_browser_protection_headers(self):
        r = self.client.get("/login")
        self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(r.headers.get("Referrer-Policy"), "same-origin")
        self.assertIn("HttpOnly", r.headers.get("Set-Cookie", ""))
        self.assertIn("SameSite=Lax", r.headers.get("Set-Cookie", ""))

    def test_run_py_refuses_to_start_twice(self):
        """Windows lets two servers share a port - users would randomly reach an old copy."""
        import ast
        import socket
        import types
        # load only already_running() - importing run.py would open the live database
        with open(os.path.join(ROOT, "run.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "already_running")
        run = types.SimpleNamespace()
        scope = {"socket": socket}
        exec(compile(ast.Module([fn], []), "run.py", "exec"), scope)
        run.already_running = scope["already_running"]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            self.assertTrue(run.already_running(s.getsockname()[1]))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]                 # bound but closed again below = nobody listening
        self.assertFalse(run.already_running(free))


if __name__ == "__main__":
    unittest.main()
