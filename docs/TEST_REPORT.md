# AFPL Kaizen Portal – Test report

**Date:** 24-12-2026  **Version:** working copy of 24-12-2026 (not yet committed)
**Tested on:** the portal PC (Windows 11, 4 CPUs, 8 GB RAM), Python 3.15, Waitress with 8 threads, SQLite 3.53 in WAL mode.
**Data:** automatic tests use small throw-away databases. Speed and load tests use a **made-up** register of
25,000–30,000 kaizens, 400 Employee, 50 Supervisor and 26 HOD logins. The live database was never used for testing.
Only a copy was opened, once, to check the upgrade.

---

## 1. Result in short

| Area | Result |
|---|---|
| Automatic tests | **187 tests – all OK** (about 3 minutes) |
| Hindi texts | 1,155 screen texts, **0 missing** |
| Real browser (Chrome) | 70 page loads: 0 script errors, 0 failed requests, no sideways scrolling on phone size |
| Load: 36 people for 150 s | 4,902 clicks, **0 errors**, normal pages 24–97 ms (median) |
| Upgrade of the live database (on a copy) | 0.42 s at first start, integrity check "ok" |

**Verdict:** ready for production use on the LAN, once the server is restarted (section 8).

---

## 2. What the automatic tests cover (187 tests)

- **Workflow:** Draft → Submit → HOD approve → Admin final approve, Return with remarks, edit, delete, correction requests, numbering (no duplicates).
- **Who sees what:** every page and action checked for every login type (Employee, Supervisor, HOD, Coordinator, Admin), including addresses typed in by hand.
- **Employee logins** given by the Supervisor, one at a time and **many at once** (paste list or Excel file, template, duplicates, wrong file, more than 100, password shown once, phone layout).
- **Copy a kaizen by number:** exact number, lower case or spaces, digits only (choice list), part number, unknown number ("not found").
- **Excel import and export**, the large-export helper process, the real AFPL register format.
- **Security:** login lock, sessions after a password change, form tokens (CSRF), unsafe links, photo size limits, script injection in names and texts.
- **Two people at once:** two approvers on one kaizen, saving while someone else edits, double import click.
- **Multi-user run on the real server** (inside the tests):

| Action | Requests | People at once | Slowest | 95 % within |
|---|---|---|---|---|
| Submit kaizen | 600 | 30 | 1.15 s | 0.58 s |
| HOD approve | 369 | 3 | 0.09 s | 0.03 s |
| Admin final approve | 310 | 2 | 0.08 s | 0.03 s |
| Import check + submit | 66 | 11 | 0.47 s | 0.15 s |

---

## 3. Security checks (tried as an attacker would)

| Check | Result |
|---|---|
| Many wrong passwords sent at the same moment | Lock after **5** guesses (10 minutes); also for "current password" on Change password |
| Password changed or reset | Every other browser logged in with the old password is logged out |
| Supervisor import naming someone else's login | Not linked; row reported "Not one of your Employee logins" |
| Import with new machine names | **0** machines added; only existing names are linked |
| Two correction requests for one kaizen | Only **1** stays pending |
| Confirm import clicked twice | Imported once (1,500 rows, not 3,000) |
| Demote the only Admin through user import | Refused; Admins stay at 1 |
| Script code typed into names, numbers, machines | Shown as text; nothing ran in the browser |
| "Forgot password" for unknown codes | Same answer as for real codes (no hint which codes exist) |

---

## 4. Speed – each page alone (made-up register of about 30,000 kaizens)

Median of 8 openings, measured on the server PC (network time on the LAN comes on top).

| Login | Page | Median | Slowest |
|---|---|---|---|
| Employee | Home / My kaizens / New kaizen | 25 / 13 / 23 ms | 136 ms |
| Supervisor | Home / Employees / Register | 44 / 20 / 15 ms | 54 ms |
| HOD | Home / Approvals / Dashboard | 43 / 51 / 42 ms | 208 ms |
| Admin | Home / Approvals / Dashboard / Register / Reports | 64 / 112 / 41 / 22 / 14 ms | 119 ms |

**Fixed during this round** (before → after, same pages alone):
- Supervisor **Employees** page: 382 ms → 20 ms.
- Supervisor and HOD **Home**: 122–136 ms → 43–44 ms.
- Approvals page with a backlog of 2,301 waiting kaizens: about 1.1 s → 112 ms. Each list now shows the oldest 100 waiting kaizens; the tab count still shows all of them.
- What changed: two new indexes, and the database now keeps its own speed statistics (refreshed at start-up and at most once an hour).

---

## 5. Load test (soak) – 36 people at once for 150 seconds

Employees submitting (about 5 new kaizens a second, far more than real use), Supervisors and HODs browsing and approving,
Admins browsing, and **two full Excel downloads of the whole register** during the run.

| Page | Clicks | Median | 95 % within | Errors |
|---|---|---|---|---|
| My kaizens | 897 | 24 ms | 71 ms | 0 |
| New kaizen (open / save) | 798 / 798 | 40 / 45 ms | 101 / 102 ms | 0 |
| Home | 754 | 56 ms | 141 ms | 0 |
| Copy search | 351 | 10 ms | 47 ms | 0 |
| Register | 303 | 34 ms | 99 ms | 0 |
| Approvals | 220 | 32 ms | 174 ms | 0 |
| Employees (Supervisor) | 177 | 33 ms | 90 ms | 0 |
| HOD approve | 57 | 97 ms | 212 ms | 0 |
| Dashboard numbers | 311 | 394 ms | 782 ms | 0 |
| Full register download (about 30,000 rows) | 2 | 35 s | – | 0 |

- **Total:** 4,902 clicks, **0 errors**.
- **Server memory:** stayed between 64 and 181 MB, with no growth over time.
- **Earlier 5-minute run:** 8,428 clicks, 0 errors, memory 61–194 MB.
- **Before the fixes in section 4,** the same load gave a median of 1.2 s for "My kaizens".
- **Dashboard:** under this load it is slower only because every new kaizen makes it recalculate. On its own it opens in about 41 ms.

---

## 6. Other measurements

| Item | Result |
|---|---|
| Full Excel register, 25,000 rows | about 27–30 s, built in a separate helper process (peak about 500 MB, at most 2 at once) |
| Employee page during that download | median 13 ms (before the helper: 723 ms) |
| 100 Employee logins added at once | 6.7 s (before: 18.5 s); other people's pages not slowed |
| First start on a copy of the live database (353 kaizens) | 0.42 s; new indexes and statistics created; integrity "ok"; next start 0.03 s |

---

## 7. Decisions and known limits

- **Copy for Employees:** an Employee can copy any **approved** kaizen by its number, but cannot open other people's kaizen pages.
- **Old open Approvals pages:** an Approve sent from a page opened before the upgrade still works. Pages opened after it also check that the kaizen was not changed meanwhile.
- **Dashboard under very heavy saving:** about 0.4 s instead of 0.04 s (see section 5). This is acceptable because the numbers load in the background.
- **Full register download** of 25,000+ rows takes about half a minute. Other users are not slowed down.
- **Not tested:** Wi-Fi or LAN delay, and very old phone browsers. Voice typing needs HTTPS or the server PC itself (see the setup guide).

---

## 8. Before going live – to do and to verify

1. **Restart the portal** with `start_server.bat`, so that all changes load. At the last check, nothing was answering on port 5000. The first start upgrades the database by itself (about half a second) and keeps a copy in `instance\before-upgrade\`.
2. Log in once with each login type (Employee, Supervisor, HOD, Admin) and open Home, Approvals and the Register.
3. Have a Supervisor try **Employees → Add many at once** with 2–3 real names, print the password list, and check that the employees can log in.
4. **Schedule the daily database backup**; it is still not scheduled (see the setup guide).
5. Do not copy `instance\` (database, imports, backups) into git or share it outside the company.

**Assumptions:**
- Real use stays well below the test load (36 people at once, 5 new kaizens a second).
- The portal stays on the same PC or a comparable one.
- It runs on the company LAN or behind the Cloudflare Tunnel described in `docs\CLOUDFLARE_TUNNEL.md`.
