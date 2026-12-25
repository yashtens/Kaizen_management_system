"""
config.py - All settings for the AFPL Kaizen Portal in one place.

Change values here (not inside the code) if you need to move the database,
change the port, or change the auto-logout time.
"""
import os

# Folder where this file lives (the project root, e.g. F:\kaizen_project)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# "instance" folder holds live data: database, uploaded photos, secret key.
# Back up this folder (the backup script does it for you).
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")


class Config:
    # --- Data locations ---------------------------------------------------
    # KAIZEN_DB environment variable can point to another file (used for testing).
    DATABASE = os.environ.get("KAIZEN_DB") or os.path.join(INSTANCE_DIR, "kaizen.db")
    UPLOAD_FOLDER = os.path.join(INSTANCE_DIR, "uploads")      # before/after photos
    BACKUP_FOLDER = os.path.join(BASE_DIR, "backups")          # daily DB backups
    BACKUP_KEEP_DAYS = 30                                      # older backups are deleted

    # --- Web server ---------------------------------------------------------
    HOST = "0.0.0.0"      # 0.0.0.0 = reachable from other PCs/phones on the LAN
    PORT = 5000

    # --- Security -----------------------------------------------------------
    IDLE_TIMEOUT_MINUTES = 30          # auto-logout after this much inactivity
    MAX_LOGIN_ATTEMPTS = 5             # wrong passwords before temporary lock
    LOCK_MINUTES = 10                  # lock duration after too many attempts
    MIN_PASSWORD_LENGTH = 6
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # --- Uploads ------------------------------------------------------------
    MAX_PHOTO_BYTES = 2 * 1024 * 1024        # 2 MB per photo (after phone-side compression)
    MAX_CONTENT_LENGTH = 12 * 1024 * 1024    # whole form upload limit
    PHOTO_MAX_SIDE_PX = 1600                 # photos are resized to this size on the server

    # --- Excel register download ---------------------------------------------
    # Up to this many rows the file is built inside the portal (about 1 second). Bigger downloads are
    # built in a separate process, so nobody else's pages slow down meanwhile (kaizen/export_worker.py).
    EXPORT_INPROCESS_MAX_ROWS = 1000

    # --- Lists --------------------------------------------------------------
    PAGE_SIZE = 25          # rows per page in Register / My Kaizens
    AUDIT_PAGE_SIZE = 50

    COMPANY_NAME = "Aakar Foundry Pvt. Ltd."

    # --- Kaizen idea sheet (form F/AFPL/QAS/48): the yellow header of the company's Excel sheet -----------
    SHEET_VENDOR_CODE = "116814"
    SHEET_VENDOR_NAME = "Aakar Foundry Pvt.Ltd."
    SHEET_CLUSTER = "BAVA CHAKAN CLUSTER"
    APP_NAME = "AFPL Kaizen Portal"
