# AFPL Kaizen Portal – Setup Guide (Windows)

This guide is for the person who will install and look after the portal. You do **not** need to be a programmer. Follow the steps in order.

---

## What you need

| Item | Detail |
|---|---|
| One office PC or server | Windows 10/11, switched on during working hours, connected to the company LAN |
| Python | Version 3.11 or newer (installed once) |
| Disk space | About 1 GB to start (photos use most of it) |
| The project folder | `kaizen_project` (this folder) |

All data stays on this PC. Nothing is sent to the internet.

---

## Step 1 – Install Python (only once)

1. Download Python for Windows from python.org on any PC with internet, and copy the installer to the server PC.
2. Run the installer. **Tick "Add python.exe to PATH"** at the bottom of the first screen, then click **Install Now**.
3. To check it, open **Command Prompt** and type:
   ```
   py --version
   ```
   You should see something like `Python 3.13.x`.

## Step 2 – Copy the project folder

Copy the whole `kaizen_project` folder to the server, for example to `D:\kaizen_project`.
(In this guide we use `D:\kaizen_project`. Use your own path if it is different.)

## Step 3 – Install the required packages (only once)

Open **Command Prompt** and type these lines one by one:

```
cd /d D:\kaizen_project
py -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
```

If the server has no internet: on a PC with internet run
`py -m pip download -r requirements.txt -d packages`, copy the `packages` folder to the server, then run
`venv\Scripts\python -m pip install --no-index --find-links packages -r requirements.txt`.

## Step 4 – Start the portal

Double-click **`start_server.bat`**.

A black window opens and shows something like:

```
AFPL Kaizen Portal is running.
Open in browser:  http://192.168.1.25:5000
```

- **Keep this window open** (you can minimise it). Closing it stops the portal.
- The database and folders are created automatically the first time.

## Step 5 – Allow other PCs and phones to connect (Windows Firewall)

The first time, Windows may ask "Allow access?" – click **Allow** for **Private networks**.

If phones still cannot connect, open Command Prompt **as Administrator** and run:

```
netsh advfirewall firewall add rule name="AFPL Kaizen Portal" dir=in action=allow protocol=TCP localport=5000
```

## Step 6 – First login and setup

1. On any PC/phone on the LAN, open the address shown in the black window, e.g. `http://192.168.1.25:5000`.
2. Pick the **language** at the top of the login page – **English** or **हिंदी** – then log in with
   **Employee code `admin`**, **password `admin@123`**. The whole portal opens in the language you picked.
3. You must set a new password immediately. **Keep the Admin password safe.**
4. Go to **Settings** and:
   - **Cells / Departments** – check the list; rename, add or deactivate as per your plant.
   - **Pillars** and **Kaizen Themes** – check the lists.
   - **Monthly targets & FY** – type the target for each month.
   - **Logins** – Admin gives **Supervisor**, **HOD** and **Admin** logins. Click **Add login**, choose the role and the department (a Supervisor or HOD must have one), or use **Bulk login import** with an Excel list (Role: Supervisor / HOD / Admin; blank = HOD).
   - **Language / भाषा** – choose the language the login page opens in for everyone (each employee can still change their own).
5. Give each Supervisor / HOD their employee code and the initial password. They must change it at first login.
6. **There is no self sign-up.** **Employee logins are given by the Supervisor**, not by Admin:
   the Supervisor opens **Employees** in the menu → **Add employee login** → employee code, name and a
   password (blank = automatic, shown once). The employee works in the Supervisor's department, can only
   fill kaizens and see their own kaizens, and their kaizens go **HOD first, then Admin**.
   For a whole team at once: **Employees → Add many at once** – paste the list (employee code and name on
   each line, straight from Excel) or upload an Excel file (download the template on that page), up to 100 at
   a time. Leave the password blank to get a different automatic password for each person: the list of
   passwords is shown **once**, so print it or write it down before leaving the page. Codes that already
   exist or appear twice in the list are skipped and shown with the reason; the rest are added.
   Admin can see, move (to another Supervisor), reset or delete Employee logins on the Logins page.
   Workers without a login still get credit: whoever enters the kaizen writes their name in **Implemented by**.

> Ask IT to give the server PC a **fixed IP address**, so the portal address never changes. You can then save it as a bookmark / home-screen shortcut on phones.

## Parts / Machines list

The **Part Name / Machine Name** box on the kaizen form is a drop-down: employees can only choose,
they cannot type. This keeps the register clean, so the dashboard and the Excel export group
correctly instead of showing "HPDC 3", "hpdc-3" and "HPDC - 3" as three different machines.

The portal starts with a ready list (HPDC, LPDC, GDC machines, furnaces, core shooters, fettling,
machining, powder coating, tool room, utilities and so on). To change it:

1. Log in as **Kaizen coordinator** or **Admin**.
2. Go to **Settings -> Parts / Machines**.
3. Add one name at a time (with an optional **code**, which becomes the equipment no. on the sheet,
   and the **department** it belongs to), or open **Add many names at once** and paste a whole list,
   one name per line.
4. A name that is already used on a kaizen cannot be deleted - **Deactivate** it instead.
   It then disappears from the drop-down, and old kaizens keep showing it.

If an employee cannot find their machine, they should ask their HOD or the Kaizen coordinator
to add it - please do not ask them to pick a wrong name.

## Language – English / हिंदी

Every screen, button, message and chart label is available in both languages.

| Where | What it does |
|---|---|
| **Login page** | Language box at the top. The whole portal opens in that language. |
| **Name menu (top right)** → Language / भाषा | Change the language any time, without logging out. |
| **Settings → Language / भाषा** | Set the default for the login page; tick the switch to put every existing user on one language. |

The choice is saved on the employee's account, so it follows them to any PC or phone.
Operators can be put on Hindi once and never have to pick again.

What is **not** translated (on purpose):

- Department, pillar, theme and part/machine names, and the kaizen text your people type –
  these are shown exactly as they were entered.
- Excel downloads – they keep the English column headings of the original "Kaizen all department"
  sheet so the files stay the same as before.

**Viewing and printing a kaizen:** every kaizen opens as the company's KAIZEN IDEA SHEET (form F/AFPL/QAS/48, the
same boxes as the Excel sheet, with the yellow Vendor Code / Vendor Name / BAVA CHAKAN CLUSTER header). Click
**Print sheet** to print it on one A4 portrait page – choose the printer, or "Save as PDF" to e-mail it inside the
company. In the print window keep **Layout: Portrait** and **Scale: Default/100 %**, and turn off "Headers and
footers". To change the vendor code, vendor name or cluster on the sheet, edit `SHEET_VENDOR_CODE`,
`SHEET_VENDOR_NAME` and `SHEET_CLUSTER` in `config.py` and restart the portal.

**To correct a Hindi word** (for example a word your shop floor uses differently):

1. Open `kaizen\translations\hi.json` in Notepad.
2. Find the English line, change the Hindi text on the right of the colon. Keep the quotes,
   the comma, and anything inside `{ }` exactly as it is.
3. Save the file and restart the portal (close the black window and run `start_server.bat` again).

If a text has no Hindi line, the portal simply shows it in English – nothing breaks.

## Voice typing – speak instead of typing

Employees who find typing difficult can **speak instead**. A **microphone
button** sits inside these boxes:

- **Kaizen form:**
  - long boxes: Kaizen idea, Problem / Present status, Countermeasure, After
    status, Bench mark, Target, Benefit, Results, Root cause, the two
    Sustenance boxes, Note, Coordinator remarks;
  - one-line boxes: Why 1–5, Other theme, Equipment name, Cell name,
    Operation, Frequency.
- **Request correction:** the request text.
- **Approvals:** the remarks on the kaizen page and in the approval queue, and
  the reason for rejecting a correction.
- **Forgot password:** the message for the admin.

There is deliberately **no** microphone on employee codes, names, passwords,
numbers, dates, search boxes or the admin master lists. Codes, numbers and
names must be exact, and spoken names would not match the employee list.

**How the employee uses it:** click the microphone (tooltip "Click to speak"),
speak, and click it again to stop. While it listens:

- the button turns red;
- the box shows a red border;
- **"Listening…"** appears under the box, with **English / हिंदी / मराठी**
  buttons to change the language straight away.

After stopping, it shows **"Microphone stopped"**. Text already in the box is
kept, and the spoken words are added at the cursor or at the end. Typing on
the keyboard stops the microphone, so typing and speaking never fight over the
box. The kaizen form also has a language bar at the top. The choice is
remembered on that computer or phone.

**Mixed speech:** with Marathi or Hindi selected, English technical words
(fixture, die, cycle time …) are usually written in Devanagari letters. This
depends on the browser's speech engine. For a sentence that is mostly English,
choose English.

**For IT – adding the microphone to another box:** add `data-voice` to the
`<textarea>` or text `<input>`. Use `{{ ' data-voice' if voice_typing_on() }}`
so the admin switch still works. Nothing else is needed: `static/js/voice.js`
is loaded on every page and wraps the box by itself.

**Free, no API key, nothing to install:** it uses the speech recognition
built into Chrome and Edge (the Web Speech API). The portal never receives,
records or stores sound. Only the recognised text goes into the box, and it is
saved like typed text.

**What it needs**
- **Google Chrome or Microsoft Edge** (Firefox has no voice typing). It works on
  PCs with a microphone or headset, and on Android phones in Chrome.
- **Internet on that computer or phone.** Chrome sends the sound to Google, and
  Edge sends it to Microsoft, to turn it into text. The portal itself stores
  only the text.
- **Permission for the microphone on the portal's address** – see below.

**Confidentiality:** because the sound goes to Google / Microsoft, tell employees
not to speak customer names, part numbers, prices or drawing details. They can
type those by hand. If management does not accept this, an admin can switch the
microphones off: **Settings → Language / भाषा → Voice typing**.

**Microphone permission (one-time set-up per device)**

Browsers allow the microphone only on `https://` pages or on `localhost`. The
portal runs on `http://<server-IP>:5000`, so on every other device the
microphone is blocked until you allow it. In that case the form shows:
"This computer does not allow the microphone for the portal yet."

- **Shop-floor Windows PCs (Chrome / Edge)** – run this once per PC, as
  administrator, giving the portal's address:

      powershell -ExecutionPolicy Bypass -File scripts\allow_voice_typing.ps1 http://192.168.1.10:5000

  Then close all browser windows and open the portal again. This allows only the
  portal's address. It does not change anything for other websites. To undo, run
  the same command with `-Remove` at the end. IT can push the same policy to all
  PCs with Group Policy: *OverrideSecurityRestrictionsOnInsecureOrigin*, for
  Chrome and for Edge.
- **Android phones (Chrome)** – open `chrome://flags/#unsafely-treat-insecure-origin-as-secure`,
  type the portal address (for example `http://192.168.1.10:5000`), set it to
  **Enabled** and tap **Relaunch**.
- **The server PC itself** – nothing to do when it is opened as `http://localhost:5000`.
- **Best long-term option:** run the portal on `https://` with a company
  certificate (ask IT). Then no per-device set-up is needed.

The first time someone taps the microphone, the browser asks
"Allow microphone?" – tap **Allow**.

**If it does not work**

| Message under the box | What to do |
|---|---|
| does not allow the microphone for the portal yet | Do the one-time set-up above on that device |
| The microphone is blocked | Click the lock icon next to the address → Microphone → Allow |
| No microphone found | Plug in a USB headset, or check Windows Settings → Privacy → Microphone |
| Voice typing needs internet | That PC or phone has no internet access |
| Nothing was heard | Speak closer to the microphone. In a noisy bay, use a headset |

## Step 7 – Start automatically when the PC starts (recommended)

1. Press `Win + R`, type `shell:startup`, press Enter.
2. Right-click `start_server.bat` → **Create shortcut**, and move the shortcut into the Startup folder that opened.

(For a server that is not logged in, ask IT to create a Task Scheduler task "At startup" that runs `start_server.bat`.)

---

## Importing the Excel register

### Easiest way – from the portal (Admin only)

1. Take a backup first: double-click `backup_daily.bat`.
2. Log in as **Admin** → left menu **Administration → Import Excel** (also on the Settings page).
3. Drop the register file (.xlsx or .xls) on the box, choose
   - **Add only new kaizens** (recommended) – rows already in the portal are skipped, so an updated register can be uploaded again and again, or
   - **Replace the earlier Excel import** – kaizens imported before are deleted and loaded again (kaizens entered in the portal are not touched).
4. Press **Check file**. Nothing is saved yet: you see how many rows will be imported, rows already in the portal, rows with errors, and the list of rows to check (ERROR / WARNING / INFO, same as below). **Download check report** gives the same list in Excel.
5. Press **Import N kaizens now**. The kaizens appear in the Register and on the Dashboard straight away; the import is written in the Audit Log.

The sheet with a "Kaizen Idea" column and its heading row are found automatically. The single-kaizen QAS/48 idea sheet is a form, not a register, and cannot be imported this way.

### From the command line (IT)

Do this after Step 6 (so that cells and users already exist – this links more kaizens to employees).

1. Copy `Kaizen monitoring sheet 25-26.xlsx` into the project folder.
2. Take a backup first: double-click `backup_daily.bat`.
3. Open Command Prompt:
   ```
   cd /d D:\kaizen_project
   venv\Scripts\python scripts\import_excel.py "Kaizen monitoring sheet 25-26.xlsx" --dry-run
   ```
   `--dry-run` only checks – nothing is saved. Read the columns it found and the summary.
4. Open the **import_report_….xlsx** file created in the project folder. Sheet "Rows to check" lists problems by Excel row number:
   - **ERROR** – row not imported (e.g. no date and no month)
   - **WARNING** – imported, but please check (e.g. employee not found, blank pillar)
   - **INFO** – automatically corrected (e.g. new cell added, theme saved as "Other")
5. If it looks fine, run the real import (same line without `--dry-run`):
   ```
   venv\Scripts\python scripts\import_excel.py "Kaizen monitoring sheet 25-26.xlsx"
   ```
6. To import again after fixing the Excel: add `--replace` (deletes the previously imported rows first), or `--add` (adds only rows not yet in the portal).

Imported rows are marked **Approved** and **Imported**. Each gets a new number `KZ-2526-0001…`; the old Sr. No. is kept as "Old Excel no.".

What the import corrects automatically (all listed in the report as INFO, so they can be checked):

| In the Excel | In the portal |
|---|---|
| `CORE SHOP`, ` core shop`, `FETLING` | `Core Shop`, `Core Shop`, `Fettling` |
| `P,C,S,Q`, `P, C`, `S, P,Q,C,D` | `P,Q,C,S`, `P,C`, `P,Q,C,D,S` |
| Theme `Improve Quality`, `To improve the SMED…` | `Quality improvement`, `Set-up time reduction` (others → `Other` with the text kept) |
| HD `NO`, `_`, blank / `1(GDC)` | `0` / `1` |
| MP worthy `NO`, `0`, blank | `No` |

**Pillar:** only pillar codes (JH, KK, PM, QM, SHE, ET) are imported. If the "Pillar Name" column holds a person's name (as in the GDC/LPDC/CS sheet), the pillar is left blank and listed as a WARNING – the coordinator can set it later with **Edit**.

**Tip:** add all employees (Settings → Bulk import) **before** importing, so that "Implemented By" names are linked to their logins and they see their old kaizens in **My Kaizens**. Names must be spelt the same way as in the Excel.

If the sheet in your file is not called "Kaizen all department", the script uses the sheet that has a "Kaizen Idea" heading. To choose a sheet yourself, add `--sheet "Sheet name"`.

---

## Dashboard (live, like Power BI)

- The dashboard **updates by itself within about 5 seconds** when a kaizen is submitted, approved, edited or deleted, or when a target or master list changes. The green **LIVE** badge shows it is connected; **Offline – retrying** means the PC lost the network.
- **Filter boxes apply instantly.** **Click any bar, slice, scorecard row or heatmap cell** to filter the whole dashboard; click it again (or the × on the filter chip) to remove. **Open these kaizens in Register →** shows the actual kaizens behind the numbers.
- Five pages: Overview · Departments · Pillars & themes · Savings & improvement · People & approvals. Every chart has **View data**.
- Monthly targets are for the whole plant, so the target line and "% achieved" are **hidden when a department, pillar, theme, letter or person filter is on**.
- **TV mode** (shop-floor screen): full screen, pages change every 30 seconds. Press **Esc** to exit. Note: the 30-minute auto logout still applies, so a TV left unattended will return to the login page.

## Daily backup

`backup_daily.bat` saves a copy of the database in the `backups` folder (last 30 days kept) and copies the photos to `backups\uploads`. It is safe to run while people are using the portal.

Schedule it once:

1. Open **Task Scheduler** → **Create Basic Task**.
2. Name: `AFPL Kaizen backup` → Trigger: **Daily**, time e.g. **1:00 PM** (lunch time, PC is on).
3. Action: **Start a program** → Browse to `D:\kaizen_project\backup_daily.bat`.
4. Finish. Right-click the task → **Run** once to test. Check `backups\backup_log.txt`.

**Important:** once a week, copy the `backups` folder to another PC, NAS or USB drive. A backup on the same disk does not help if the disk fails.

### Restore from a backup

1. Close the black server window.
2. Rename `instance\kaizen.db` to `kaizen_old.db` (keep it, just in case).
3. Copy the backup file you want (e.g. `backups\kaizen_20251215_1300.db`) to `instance\` and rename it to `kaizen.db`.
4. Delete `instance\kaizen.db-wal` and `instance\kaizen.db-shm` if they exist.
5. Start `start_server.bat` again.

---

## Many users at the same time – and checking the portal after a change

The portal is built for many people working together on the LAN:

- **Waitress server, 8 threads** (`run.py`) – 8 requests are handled at the same moment; more simply wait a fraction of a second.
- **Database in WAL mode** – everybody can read (Register, Dashboard) while someone saves; a save that meets another save waits up to 15 seconds instead of failing.
- **Kaizen numbers** are given in one database step and must be unique – two people submitting together never get the same number.
- **Approve / Return / Edit are protected** – if two approvers press Approve on the same kaizen, only the first counts; the second is told "someone else handled this kaizen just now". If someone saves a kaizen while another person has its edit form open, the second save is refused with a message and what they typed is kept on screen – nobody's work is silently overwritten.
- **Approvers approve what they saw** – if the kaizen was changed after the HOD / Admin opened the page, Approve, Return and Bulk approve do nothing and say "was changed after you opened it"; open it again and check the new details.
- **Big Excel downloads do not slow anybody down** – a register of more than 1 000 rows is built in a separate helper process (`kaizen/export_worker.py`), so other people's pages stay fast meanwhile. The limit is `EXPORT_INPROCESS_MAX_ROWS` in `config.py`. Measured on a made-up register of 25 000 kaizens: the full download takes about 30 s, and an Employee's page stayed at about 15 ms during it.
- **Import is never done twice** – clicking Confirm twice (or in two tabs) imports the file once; the second click says the file is being imported already.
- **Approval queue stays quick with a big backlog** – each list on the Approvals page shows the oldest 100 kaizens (the ones to handle first) with "Showing the oldest 100 of N"; the next ones appear as these are handled. The count on the tab is always the full number.
- **The database keeps its own speed statistics** – at every start of the portal, and at most once an hour after that, it refreshes the statistics SQLite uses to choose the fast way to read the register (`PRAGMA optimize`). Nothing to do for you.
- **Logins** – 5 wrong passwords lock a login for 10 minutes, also when many attempts arrive at the same moment, and also for a wrong "current password" on Change password. When a password is changed or reset, every other browser still logged in with it is logged out.

**Run all automatic checks** (takes about 3 minutes; do this after every change, before restarting the live server):
```
cd /d D:\kaizen_project
venv\Scripts\python -m unittest discover -s tests
```
The last line must say **OK**. "ERROR in app" lines printed during the run are deliberate test errors and are fine.

Test report with what was checked and measured: `docs\TEST_REPORT.md`.

The check `tests\test_multiuser.py` starts the real server on a test database and lets 30 employees submit, 3 approvers approve the same kaizens and the admin check an Excel import – all at the same moment. For a bigger run: `set LOAD_USERS=80` before the command. (Tested: 80 people, 1 600 requests – 95 % answered within 0.8 s.)

**Error log for IT:** unexpected errors are written to `instance\logs\portal.log` (5 files of 1 MB are kept). Users only see a friendly "Something went wrong" page.

---

## Common problems

| Problem | What to do |
|---|---|
| Phone shows "site can't be reached" | Check the phone is on the company Wi-Fi (not mobile data), the black window is open, and Step 5 (firewall) is done. |
| Admin password forgotten | Command Prompt: `venv\Scripts\python scripts\reset_admin.py NewPass123` then log in as `admin`. |
| Employee forgot password | Employee clicks "Forgot password" on the login page; Admin sees it in **Settings → Password requests** and resets it. |
| "Too many wrong attempts" | Wait 10 minutes, or Admin resets the password (this also unlocks). |
| "This form has expired" | The page was open too long. Go back, reload the page and submit again. |
| Portal opens in the wrong language | Click your name (top right) → **Language / भाषा** and pick the one you want. To change it for everybody, use **Settings → Language / भाषा**. |
| Hindi shows as empty boxes □□□ | The PC/phone is missing a Devanagari font. On Windows: Settings → Time & Language → Language → add **Hindi** (language pack). |
| Machine or part name not in the drop-down | Coordinator or Admin adds it in **Settings → Parts / Machines**. Employees cannot type a new name on purpose, so that the register stays clean. |
| An old kaizen asks for the Part / Machine again | It was imported with a name that is not in the list. Pick the matching name (or add it in **Settings → Parts / Machines** first) and save. |
| Port 5000 already in use | Change `PORT = 5000` in `config.py` to e.g. 5050 and restart. |

## Files and folders

| Path | What it is |
|---|---|
| `start_server.bat` | Starts the portal |
| `backup_daily.bat` | Daily backup |
| `config.py` | Settings (port, auto-logout time, backup days) |
| `instance\kaizen.db` | **The database – all kaizens and users** |
| `instance\uploads\` | Before/after photos |
| `instance\secret_key.txt` | Login security key – do not share or delete |
| `backups\` | Backup copies |
| `scripts\import_excel.py` | One-time Excel import |
| `scripts\reset_admin.py` | Emergency admin password reset |
| `scripts\i18n_check.py` | Lists screen texts that still have no Hindi |
| `kaizen\translations\hi.json` | **All Hindi texts** – edit in Notepad to correct a word |
| `kaizen\` | The program code |
| `tests\` | Automatic checks (`venv\Scripts\python -m unittest discover -s tests`) |

Follow the company IT and EHS procedures for the server PC (UPS power, access control).
