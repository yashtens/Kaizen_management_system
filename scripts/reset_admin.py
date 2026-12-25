"""
reset_admin.py - Emergency: reset (or create) the 'admin' login if the
Admin password is lost.

Run:  venv\\Scripts\\python scripts\\reset_admin.py  NewPassword123
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from werkzeug.security import generate_password_hash  # noqa: E402

from config import Config  # noqa: E402
from kaizen.db import connect, init_schema  # noqa: E402


def main():
    if len(sys.argv) < 2 or len(sys.argv[1]) < 6:
        print("Usage: python scripts\\reset_admin.py <new password, min 6 characters>")
        return 1
    os.makedirs(os.path.dirname(Config.DATABASE), exist_ok=True)
    conn = connect(Config.DATABASE)
    init_schema(conn)
    pw = generate_password_hash(sys.argv[1])
    row = conn.execute("SELECT id FROM users WHERE emp_code = 'admin'").fetchone()
    if row:
        conn.execute("UPDATE users SET password_hash = ?, role = 'admin', active = 1, failed_logins = 0, "
                     "locked_until = NULL, must_change_password = 1, session_version = session_version + 1 "
                     "WHERE id = ?", (pw, row["id"]))
    else:
        conn.execute("INSERT INTO users(emp_code, name, password_hash, role, can_download) "
                     "VALUES ('admin', 'Administrator', ?, 'admin', 1)", (pw,))
    conn.execute("INSERT INTO audit_log(action, entity, entity_id, ip) VALUES ('reset_password', 'user', 'admin', 'script')")
    conn.commit()
    conn.close()
    print("Admin password reset. Log in with employee code 'admin' and the new password.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
