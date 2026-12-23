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
Only **two kinds of login**: **HOD** and **Admin**. There is no self sign-up – **Admin decides who gets a
login** (Settings → Logins (HOD / Admin), one by one or by Bulk import from Excel). Workers and
supervisors have no login: the HOD enters their kaizen and types the worker's name in
"Implemented by", so the worker still gets the credit.

| Role | Submit | Edit | Approve | Dashboard | Download | Settings |
|---|---|---|---|---|---|---|
| HOD (department super admin) | yes, for any worker | own entries + own dept (cannot move it to another dept) | step 1 for own dept | yes | own dept* | – |
| Admin | yes | all | final approval (step 2), all depts | yes | all | everything + audit log; gives / removes logins |

\* "Can download" is ticked by default for new HODs; Admin can untick it per user.
A kaizen a HOD enters for **their own department** skips step 1 (the HOD has already checked it) and goes
straight to Admin for the final approval.
Drafts are private to the person who made them (not visible even to Admin) until submitted.

Old accounts: former **Supervisor** logins (role "Supervisor (no login)") can no longer log in; they are kept
for history, not deleted. Admin sees a yellow notice on the Logins page and can change such an account
to HOD to give it a login again, or deactivate it. Old "Kaizen coordinator" accounts still work like Admin
but may only give HOD logins.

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
- Screen text in code: wrap it in `_("...")` (Python) or `{{ _('...') }}` (templates) or
  `AFPL.t('...')` (browser scripts), then add the Hindi line to `kaizen/translations/hi.json`.
  Browser texts must also be listed in `JS_KEYS` in `kaizen/i18n.py`.
- Add a third language: create `kaizen/translations/<code>.json` and add the code to
  `LANGUAGES` in `kaizen/i18n.py`. Nothing else changes.
