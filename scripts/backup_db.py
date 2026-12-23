"""
backup_db.py - Safe daily backup of the Kaizen database.

Uses SQLite's own backup function, so it is safe even while people are using
the portal. Keeps the last BACKUP_KEEP_DAYS days (see config.py).

Run:  venv\\Scripts\\python scripts\\backup_db.py
(backup_daily.bat runs this and also copies the photos folder.)
"""
import glob
import os
import sqlite3
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import Config  # noqa: E402


def main():
    os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)
    if not os.path.exists(Config.DATABASE):
        print("Database not found:", Config.DATABASE)
        return 1
    target = os.path.join(Config.BACKUP_FOLDER, f"kaizen_{datetime.now():%Y%m%d_%H%M}.db")
    src = sqlite3.connect(Config.DATABASE)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()

    # Quick check that the backup opens and has data
    check = sqlite3.connect(target)
    n = check.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0]
    ok = check.execute("PRAGMA integrity_check").fetchone()[0]
    check.close()
    print(f"Backup saved: {target}  ({n} kaizens, integrity: {ok})")

    # Delete old backups
    limit = time.time() - Config.BACKUP_KEEP_DAYS * 86400
    for path in glob.glob(os.path.join(Config.BACKUP_FOLDER, "kaizen_*.db")):
        if os.path.getmtime(path) < limit:
            os.remove(path)
            print("Old backup removed:", os.path.basename(path))
    return 0 if ok == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
