# AFPL Kaizen Portal

A web app for Aakar Foundry Pvt. Ltd. that replaces "Kaizen monitoring sheet 25-26.xlsx".
Every employee can log in from a phone or PC, submit and correct their own kaizens, and see live charts.
Only authorised users can download data.
The portal works in **English or Hindi (हिंदी)** - the employee picks the language on the login page.
The add/edit form follows our own **Kaizen Idea Sheet, F/AFPL/QAS/48 Rev 01**, so what is on paper is on the screen.

- **Setup (Windows, non-programmer):** [docs/SETUP_GUIDE.md](docs/SETUP_GUIDE.md)
- **Start:** double-click `start_server.bat`, then open `http://<server-ip>:5000`
- **First login:** `admin` / `admin@123` (you must change it immediately)

## Technology
Python 3 + Flask, SQLite (one file), Bootstrap 5 and Chart.js (bundled locally, no internet needed),
openpyxl (Excel), Pillow (photo compression), Waitress (server).

## Folder structure
```
kaizen_project/
├── run.py                  start the app (python run.py  |  python run.py --dev)
├── config.py               all settings
├── requirements.txt
├── start_server.bat        double-click to start
├── backup_daily.bat        schedule daily in Task Scheduler
├── docs/SETUP_GUIDE.md
├── scripts/
│   ├── import_excel.py     Excel register import from the command line (same as Admin > Import Excel)
│   ├── backup_db.py        safe SQLite backup, keeps 30 days
│   ├── reset_admin.py      emergency admin password reset
│   └── i18n_check.py       lists screen texts that still have no Hindi
├── tests/                  automatic checks: test_smoke.py (workflow), test_import.py (Excel import),
│                           test_language.py (English / Hindi), test_sheet.py (QAS 48 sheet)
├── instance/               LIVE DATA (created on first start): kaizen.db, uploads/, secret_key.txt
└── kaizen/                 the application
    ├── __init__.py         app factory, CSRF check, error pages
    ├── db.py               database helpers + first-time master data
    ├── schema.sql          all tables
    ├── auth.py             login, logout, idle logout, passwords
    ├── permissions.py      who may do what (checked on the server)
    ├── helpers.py          FY/month helpers, text clean-up, audit log
    ├── i18n.py             English / Hindi screen texts
    ├── translations/hi.json  every Hindi text (edit in Notepad)
    ├── kaizen_service.py   form validation, kaizen numbers, photos, filters
    ├── excel.py            Excel exports (register + summaries)
    ├── views/              one file per menu section:
    │   home, kaizens, approvals, register, dashboard, reports, settings, audit
    ├── templates/          HTML pages (Jinja2)
    └── static/             css, js, vendor (Bootstrap, Chart.js)
```

## The kaizen sheet (form F/AFPL/QAS/48)
The **kaizen page shows the kaizen as the company's KAIZEN IDEA SHEET** (layout of the Excel sheet
"Audto supression and iOT.xlsx": yellow Vendor Code / Vendor Name / cluster header, then the form), for every login
that may open the kaizen; portal-only fields (implementation date, HD numbers, MP worthy, cost saved, approved by)
are in "More details" below it. **Print sheet** opens `/kaizen/<id>/sheet` and the print window: one A4 portrait
page (Ctrl+P on the kaizen page prints the same). Very long texts are shrunk just enough to stay on one page.
The form labels stay in English (controlled company form). Header values: `SHEET_VENDOR_CODE`,
`SHEET_VENDOR_NAME`, `SHEET_CLUSTER` in `config.py`.
Files: `templates/kaizen/_qas_sheet.html`, `static/css/sheet.css`, `kaizen_service.sheet_view()`;
test `tests/test_print_sheet.py`.

The Add/Edit Kaizen page has the same boxes as the printed sheet, in eight blocks:

| Block | What goes in it |
|---|---|
| 1. Where | Department, **Part Name / Machine Name**, and (optional) circle no., equipment no./name, cell no./name, operation |
| 2. Type of kaizen | P/Q/C/D/S/M, activity (pillar), theme, type, loss no. |
| 3. Kaizen details | Idea, problem / present status, countermeasure, after status, bench mark, target, benefit, results, before/after photos and numbers |
| 4. Why-why | W1 to W5 and the root cause |
| 5. When and who | Kaizen start, finished, implementation date, implemented by, team members |
| 6. Sustenance | What to do / How to do / Frequency, note |
| 7. HD, MP and cost | HD applicability & implemented, MP worthy, the HD scope & plan rows, material + labour + total cost, cost saved per year |
| 8. Registration | Reg. no., reg. date, registered by (coordinator and admin only) |

**Only four boxes must be filled before submitting:** Department, Part Name / Machine Name,
Kaizen Idea and Implementation Date. Everything else can be left blank and completed later -
the meter at the top right shows how much of the sheet is filled.
Anything that *is* typed is still checked (a date must be a real date, a number must be a number).

**Part Name / Machine Name is chosen from a list, never typed.** The list is kept in
*Settings -> Parts / Machines* by the coordinator or admin, who can give each entry a code
(the equipment no., filled in automatically on the sheet) and a department, add many names at once
by pasting one per line, and deactivate names that are no longer used.
On the form the list can be searched, and it shows the chosen department's machines first.
When the portal is upgraded, every part name already used on an existing kaizen is added to the
list automatically, so nothing is lost.

## Logins and roles
Four kinds of login. There is no self sign-up.
**Admin gives Supervisor, HOD and Admin logins** (Settings → Logins, one by one or by Bulk import from Excel).
**A Supervisor gives Employee logins** to the employees working under them (menu **Employees**).

| Role | Submit | Edit | Approve | Sees | Download | Gives logins |
|---|---|---|---|---|---|---|
| Employee (given by a Supervisor) | yes, own department only | own entries until the HOD approves | – | **only own kaizens** (Home, New kaizen, My Kaizens) | – | – |
| Supervisor | yes, own department only | own entries until the HOD approves | – | Register, Dashboard, Reports (own dept), Import Excel, own Employees' kaizens | own dept* | Employee logins (own department) |
| HOD (department super admin) | yes, for any worker | own entries + own dept (cannot move it to another dept) | step 1 for own dept | everything | own dept* | – |
| Admin | yes | all | final approval (step 2), all depts | everything + audit log | all | Supervisor, HOD, Admin |

\* "Can download" is ticked by default for new Supervisors / HODs; Admin can untick it per user.

Approval chain is the same for everyone: **HOD of the department first, then Admin**. Admin's Approve stays
locked until the HOD has approved (except in a department with no HOD login).
A kaizen a HOD enters for **their own department** skips step 1 and goes straight to Admin.
Drafts are private to the person who made them (not visible even to Admin) until submitted.

**Employee logins** (added 2026-12-23):
- The Supervisor opens **Employees → Add employee login**, types the employee code and name, and gives the
  password (or leaves it blank for an automatic one, shown once). The employee must change it at first login.
- The department is always the Supervisor's. The Supervisor can rename, reset the password or switch the login
  off (**Active**); "forgot password" requests of their employees show on the Employees page.
- **Add many at once** (`/team/bulk`, added 2026-12-24): paste "code, name" lines or upload an Excel file
  (template at `/team/template.xlsx`), up to 100 per go. One password for all, or blank = a different
  automatic password each, shown once with a Print button. Existing / repeated codes are skipped with the
  reason. Passwords are hashed on 2 threads so the rest of the portal stays quick (100 logins ≈ 7 s).
- An Employee sees only their own kaizens. Register, Dashboard, Reports, Approvals and Settings are blocked
  on the server, even if the address is typed.
- Admin sees Employee logins on the Logins page (with their Supervisor), can move one to another Supervisor
  (the department follows), reset or delete it, but cannot create one. A Supervisor who still has Employee
  logins cannot be deleted or given another role until they are moved. If the Supervisor's department
  changes, their Employees move with them.
- First start after this upgrade: the users table is rebuilt once to allow the new role. A full copy of the
  database is saved first in `instance/before-upgrade/`.

Old "Kaizen coordinator" accounts still work like Admin but may only give Supervisor / HOD logins.

## Language (English / हिंदी)
Everything an employee sees - menus, forms, buttons, charts, error messages and pop-ups -
follows the language chosen at login.

| Where | What it does |
|---|---|
| **Login page** | Language box at the top. The whole portal opens in that language. |
| **Name menu (top right)** | Switch language at any time. |
| **Settings > Language / भाषा** | The default for the login page and for anyone who has not chosen yet; option to apply one language to every user. |

The choice is kept on the user's account, so it follows them to any PC or phone.
Each page is decided in this order: the login choice > the language saved on the account >
the Settings default > English.

Names typed by your own people - departments, pillars, themes, part/machine names and the
kaizen text itself - are shown exactly as entered. They are data, not screen text, so they are
never translated. Excel downloads keep the English column headings of the original register sheet,
so the files stay the same as before.

**To correct or add a Hindi word:** open `kaizen/translations/hi.json` in Notepad, find the
English line and change the Hindi text on the right, save, and restart the server.
Anything without a Hindi line simply shows in English - nothing breaks.
Run `venv\Scripts\python scripts\i18n_check.py` to list what still needs Hindi.

## Developer notes
- Run tests: `venv\Scripts\python -m unittest discover -s tests -v`
- Developer mode with auto-reload: `venv\Scripts\python run.py --dev`
- Register export column order: edit `REGISTER_COLUMNS` in `kaizen/excel.py`.
- Import column names: edit `HEADER_SYNONYMS` in `kaizen/kaizen_import.py` (used by the Import Excel page and the script).
- Use another database file temporarily: set environment variable `KAIZEN_DB`.
- Speed on a big register: `venv\Scripts\python scripts\perf_check.py --kaizens 25000` builds a made-up
  database and times every main page per login (never touches the live database).
- Big Excel register downloads run in `kaizen/export_worker.py` (a separate process) above
  `EXPORT_INPROCESS_MAX_ROWS` rows, so the portal stays fast for everybody else.
- Any change of kaizen status or content: one conditional `UPDATE ... WHERE id = ? AND status = ...`
  with a rowcount check, and `row_version = row_version + 1`. Approve forms send the `rv` they showed.
- Indexes for the busy pages are in `kaizen/schema.sql` (`ix_kz_status_month`, `ix_kz_latest_approved`, …);
  `tests/test_speed.py` checks the planner really uses them on a register of 3 000 kaizens with statistics.
  `db.optimize()` refreshes the statistics at start-up and at most hourly - keep it.
- The Approvals page shows at most `QUEUE_LIMIT` (100) kaizens per list, oldest first (`views/approvals.py`).
- Test report: `docs/TEST_REPORT.md`.
- Screen text in code: wrap it in `_("...")` (Python) or `{{ _('...') }}` (templates) or
  `AFPL.t('...')` (browser scripts), then add the Hindi line to `kaizen/translations/hi.json`.
  Browser texts must also be listed in `JS_KEYS` in `kaizen/i18n.py`.
- Add a third language: create `kaizen/translations/<code>.json` and add the code to
  `LANGUAGES` in `kaizen/i18n.py`. Nothing else changes.
