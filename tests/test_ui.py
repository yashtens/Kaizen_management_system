# -*- coding: utf-8 -*-
"""
UI upgrade (design system, Lucide icons, Home dashboard, Register sorting and date range,
photo drop boxes, double-submit guard).

Server side: what each page shows, for whom, and that sorting / date filters reach the SQL
only through a fixed list. Browser side (when Chrome / Edge can run headless): the Home
chart and its "View data" table, the double-submit guard, the photo drop boxes, the date
filter that waits for a full year, and no sideways scrolling on a 390 px phone screen.
"""
import html as html_lib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta

from openpyxl import load_workbook

import test_smoke
import test_voice


class UiHelpers:
    """Shared by the page tests and the browser tests (no tests here)."""
    def approved(self, **over):
        """E1 submits a Core Shop kaizen; H1 (HOD) then Admin approve it. Returns its id."""
        r = self.client_for("E1").post("/kaizen/new", data=self.form(action="submit", **over))
        self.assertEqual(r.status_code, 302)
        with closing(self.db()) as conn:
            kid = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        self.client_for("H1").post(f"/approvals/{kid}/approve")
        self.client_for("admin").post(f"/approvals/{kid}/approve")
        with closing(self.db()) as conn:
            self.assertEqual(conn.execute("SELECT status FROM kaizens WHERE id = ?", (kid,)).fetchone()[0], "Approved")
        return kid

    @staticmethod
    def order(page, *words):
        """Positions of the words in the page (all must be there)."""
        return [page.index(w) for w in words]


class UiTest(UiHelpers, test_smoke.PortalTest):

    # ---------------------------------------------------------------- Register
    def test_register_sorts_by_column_on_the_server(self):
        self.approved(part_machine="Alpha part", cost_saved="100")
        self.approved(part_machine="Bravo part", cost_saved="300")
        self.approved(part_machine="Charlie part", cost_saved="200")
        admin = self.client_for("admin")

        page = admin.get("/register?sort=saved&dir=desc").get_data(as_text=True)
        a, b, c = self.order(page, "Alpha part", "Bravo part", "Charlie part")
        self.assertTrue(b < c < a, "most saved first")
        self.assertIn('aria-sort="descending"', page)
        # clicking the same column again turns the order round (other filters stay in the link)
        self.assertRegex(page, r'class="th-sort" href="/register\?[^"]*sort=saved&amp;dir=asc"')

        page = admin.get("/register?sort=saved&dir=asc").get_data(as_text=True)
        a, b, c = self.order(page, "Alpha part", "Bravo part", "Charlie part")
        self.assertTrue(a < c < b, "least saved first")
        self.assertIn('aria-sort="ascending"', page)

        page = admin.get("/register?sort=part").get_data(as_text=True)       # text: A to Z first
        a, b, c = self.order(page, "Alpha part", "Bravo part", "Charlie part")
        self.assertTrue(a < b < c)

        # anything not in the list falls back to newest first – never reaches the SQL
        r = admin.get("/register?sort=k.id;DROP TABLE kaizens&dir=sideways")
        self.assertEqual(r.status_code, 200)
        page = r.get_data(as_text=True)
        a, b, c = self.order(page, "Alpha part", "Bravo part", "Charlie part")
        self.assertTrue(c < b < a, "default: newest first")
        self.assertRegex(page, r'href="/register\?[^"]*sort=date&amp;dir=asc"')   # date column is the sorted one
        with closing(self.db()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM kaizens").fetchone()[0], 3)

        # the sort stays when moving to the next page, and is not counted as a filter
        self.app.config["PAGE_SIZE"] = 2
        page = admin.get("/register?sort=saved&dir=desc").get_data(as_text=True)
        self.assertRegex(page, r'href="/register\?[^"]*page=2[^"]*"')
        nxt = re.search(r'href="(/register\?[^"]*page=2[^"]*)"', page).group(1)
        self.assertIn("sort=saved", nxt)
        self.assertIn("dir=desc", nxt)
        self.assertNotIn('class="nav-badge ms-1"', page)

    def test_register_date_range(self):
        today = date.today()
        self.approved(part_machine="Today part", impl_date=today.isoformat())
        self.approved(part_machine="Ten days part", impl_date=(today - timedelta(days=10)).isoformat())
        self.approved(part_machine="Forty days part", impl_date=(today - timedelta(days=40)).isoformat())
        admin = self.client_for("admin")
        start, end = (today - timedelta(days=15)).isoformat(), today.isoformat()

        page = admin.get(f"/register?date_from={start}&date_to={end}").get_data(as_text=True)
        self.assertIn("Today part", page)
        self.assertIn("Ten days part", page)
        self.assertNotIn("Forty days part", page)
        self.assertIn(f'value="{start}"', page)                  # the boxes keep the dates
        self.assertIn('class="nav-badge ms-1">2<', page)          # two filters in use

        # typed the wrong way round: still the same range
        page = admin.get(f"/register?date_from={end}&date_to={start}").get_data(as_text=True)
        self.assertIn("Ten days part", page)
        self.assertNotIn("Forty days part", page)

        # only a start date / only an end date
        page = admin.get(f"/register?date_to={(today - timedelta(days=20)).isoformat()}").get_data(as_text=True)
        self.assertIn("Forty days part", page)
        self.assertNotIn("Ten days part", page)

        # a broken date is ignored, not an error
        r = admin.get("/register?date_from=2026-13-45&date_to=yesterday")
        self.assertEqual(r.status_code, 200)
        page = r.get_data(as_text=True)
        for part in ("Today part", "Ten days part", "Forty days part"):
            self.assertIn(part, page)

        # the Excel download follows the same range and says so in its header
        r = admin.get(f"/reports/register.xlsx?date_from={start}&date_to={end}")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        cells = [str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value]
        text = " ".join(cells)
        self.assertIn("Ten days part", text)
        self.assertNotIn("Forty days part", text)
        self.assertIn(f"{start[8:]}-{start[5:7]}-{start[:4]}", text)

    # ---------------------------------------------------------------- Home
    def test_admin_home_trend_recent_and_hd_rate(self):
        page = self.client_for("admin").get("/").get_data(as_text=True)
        self.assertIn("No approved kaizens in this FY yet.", page)
        self.assertIn("No submissions yet.", page)
        self.assertNotIn("chart.umd.min.js", page)               # no chart, no chart library

        self.approved(part_machine="Alpha part")                   # HD 1 of 3 (form default)
        self.approved(part_machine="Bravo part")
        self.client_for("E1").post("/kaizen/new", data=self.form(action="submit", part_machine="Waiting part"))
        page = self.client_for("admin").get("/").get_data(as_text=True)

        data = json.loads(html_lib.unescape(re.search(r'id="trendJson">(.*?)</script>', page, re.S).group(1)))
        self.assertEqual(sum(data["values"]), 2)
        self.assertEqual(len(data["values"]), 12)                  # April to March
        self.assertEqual(data["months"][0][5:], "04")
        self.assertEqual(data["url"], "/register")                 # whole plant
        self.assertIn("Whole plant", page)
        self.assertIn("chart.umd.min.js", page)
        self.assertIn('data-table-toggle aria-controls="trendData"', page)

        # recent submissions: newest first, waiting ones too, with their status
        self.assertIn("Recent submissions", page)
        w, b, a = self.order(page, "Waiting part", "Bravo part", "Alpha part")
        self.assertTrue(w < b < a)
        self.assertIn("Waiting for HOD", page)
        # HD implemented 2 of 6 applicable
        self.assertIn("33% of 6 applicable", page)
        # Admin's numbers come from the plant; no personal feed duplicated under the table
        self.assertNotIn("Latest approved kaizens in the plant", page)

    def test_hod_home_shows_own_department(self):
        self.approved(part_machine="Core part")                    # Core Shop (H1's department)
        r = self.client_for("E2").post("/kaizen/new", data=self.form(
            action="submit", cell_id=self.other_cell, part_machine="Fettling part"))
        self.assertEqual(r.status_code, 302)
        page = self.client_for("H1").get("/").get_data(as_text=True)
        data = json.loads(html_lib.unescape(re.search(r'id="trendJson">(.*?)</script>', page, re.S).group(1)))
        self.assertEqual(data["url"], f"/register?cell={self.cell}")
        self.assertEqual(sum(data["values"]), 1)
        recent = page.split('id="recentTitle"')[1].split('id="latestTitle"')[0]
        self.assertIn("Core part", recent)
        self.assertNotIn("Fettling part", recent)                  # another department's kaizen
        self.assertIn("Latest approved kaizens in the plant", page)
        self.assertNotIn("% of", page.split('id="numbersTitle"')[1].split('id="trendTitle"')[0])

    # ---------------------------------------------------------------- menu, form, icons
    def test_logins_menu_item_for_admin_only(self):
        page = self.client_for("admin").get("/settings/users").get_data(as_text=True)
        nav = page.split('<nav class="sidebar-nav">')[1].split("</nav>")[0]
        self.assertRegex(nav, r'class="nav-link active" href="/settings/users"[^>]*>\s*<svg[^>]*>.*?</svg><span class="nav-text">Logins')
        self.assertRegex(nav, r'class="nav-link " href="/settings/"')      # Settings not lit as well
        page = self.client_for("admin").get("/settings/").get_data(as_text=True)
        nav = page.split('<nav class="sidebar-nav">')[1].split("</nav>")[0]
        self.assertRegex(nav, r'class="nav-link active" href="/settings/"')
        page = self.client_for("H1").get("/").get_data(as_text=True)
        self.assertNotIn('href="/settings/users"', page)

    def test_kaizen_form_photo_boxes_and_section_icons(self):
        page = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        self.assertGreaterEqual(page.count('class="drop-zone"'), 2)
        self.assertIn("Drop a photo here or tap to choose", page)
        self.assertEqual(page.count('class="fs-ico"'), page.count('class="form-section"'))
        self.assertRegex(page, r'id="before_photo" name="before_photo" type="file"\s+accept="image/\*" aria-describedby="before_photo_hint"')

    def test_every_page_uses_one_icon_set_and_new_colours(self):
        page = self.client_for("admin").get("/").get_data(as_text=True)
        self.assertIn('<meta name="theme-color" content="#ffffff">', page)
        self.assertNotIn('stroke-width="1.8"', page)               # old hand-drawn set
        self.assertIn('stroke-width="1.75"', page)
        css = self.app.test_client().get("/static/css/app.css").get_data(as_text=True)
        for token in ("--primary: #2563eb", "--bg: #f8fafc", "--surface: #ffffff", "--text: #0f172a",
                      "--muted: #64748b", "--success: #16a34a", "--warning: #f59e0b", "--danger: #dc2626",
                      "--border: #e2e8f0"):
            self.assertIn(token, css)


    # ---------------------------------------------------------------- Dashboard in plain words
    def set_targets(self):
        """Target 10 for this month and 20 for next month (when next month is in the same FY)."""
        today = date.today()
        nxt = (today.replace(day=1) + timedelta(days=32)).strftime("%Y-%m")
        with closing(self.db()) as conn:
            conn.execute("INSERT OR REPLACE INTO monthly_targets(month_key, target) VALUES (?, 10)", (today.strftime("%Y-%m"),))
            if today.month != 3:
                conn.execute("INSERT OR REPLACE INTO monthly_targets(month_key, target) VALUES (?, 20)", (nxt,))
            conn.commit()
        return 10, (10 if today.month == 3 else 30)

    def test_dashboard_target_till_now(self):
        self.approved()
        self.approved()                                   # 2 kaizens + 2 HD implemented = 4 done
        to_date, full = self.set_targets()
        admin = self.client_for("admin")
        k = admin.get("/dashboard/data").get_json()["kpi"]
        self.assertEqual(k["target_to_date"], to_date)    # next month's target is not due yet
        self.assertEqual(k["target_sum"], full)
        self.assertEqual(k["to_date_pct"], 40)
        k = admin.get(f"/dashboard/data?cell={self.cell}").get_json()["kpi"]
        self.assertIsNone(k["to_date_pct"])               # plant target never compared to one department

    def test_dashboard_page_explains_itself(self):
        page = self.client_for("admin").get("/dashboard").get_data(as_text=True)
        for part in ('id="insights"', 'id="verdict"', 'id="c_gauge"', 'id="c_dept_bubble"', 'id="dashHelp"',
                     'id="w_dept_total"', 'id="w_gauge"', 'What the numbers say', 'How to use this dashboard'):
            self.assertIn(part, page)
        self.assertEqual(page.count('class="kpi-help'), 8)        # a "What is this?" button on every KPI card
        self.assertEqual(len(re.findall(r'class="page-intro"', page)), 5)  # one plain sentence per page
        self.assertLess(*self.order(page, 'id="c_gauge"', 'id="c_dept_total"'))   # "Are we on target?" first

# ====================================================================== browser checks
def page_driver(body):
    """Runs body (async JS filling R) after the page has loaded; the result lands in data-result,
    or is posted to the parent when the page runs inside the 390 px phone frame."""
    return ("<script>window.addEventListener('load', function () { (async function () {"
            "var R = {}; var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };"
            "try { await wait(80);\n" + body + "\n} catch (e) { R.error = String(e && e.stack || e); }"
            "var out = JSON.stringify(R);"
            "if (window.parent !== window) parent.postMessage(out, '*');"
            "else document.body.setAttribute('data-result', out); })(); });</script>")


OVERFLOW = r"""
  var vw = document.documentElement.clientWidth;
  R.overflow = document.documentElement.scrollWidth - vw;
  R.wide = [].slice.call(document.querySelectorAll('body *')).filter(function (el) {
    if (el.closest('.table-responsive, .sidebar, .modal, .toast-stack, .dash-tabs, .status-tabs')) return false;
    var r = el.getBoundingClientRect(); return r.width && r.right > vw + 1;
  }).slice(0, 5).map(function (el) { return el.tagName + '.' + el.className; });
  R.vw = vw;
"""


@unittest.skipUnless(test_voice.browser(), "No Chrome / Edge that can run headless here – browser tests skipped")
class UiBrowserTest(UiHelpers, test_smoke.PortalTest):
    set_targets = UiTest.set_targets

    def run_page(self, html, body, phone=False):
        html = html.replace('"/static/', '"file:///' + test_voice.STATIC + '/').replace("</body>", page_driver(body) + "</body>")
        page = os.path.join(self.tmp, "ui_page.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(html)
        url = "file:///" + page.replace("\\", "/")
        if phone:                                       # a real 390 px wide screen, inside a frame
            wrap = os.path.join(self.tmp, "ui_phone.html")
            with open(wrap, "w", encoding="utf-8") as fh:
                fh.write('<html><body style="margin:0"><iframe src="' + url + '" style="width:390px;height:844px;border:0">'
                         '</iframe><script>addEventListener("message", function (e) {'
                         ' document.body.setAttribute("data-result", e.data); });</script></body></html>')
            url = "file:///" + wrap.replace("\\", "/")
        out = subprocess.run(
            [test_voice.browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--allow-file-access-from-files",
             f"--user-data-dir={tempfile.mkdtemp(dir=self.tmp)}", "--window-size=1280,900",
             "--virtual-time-budget=8000", "--dump-dom", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout
        m = re.search(r'data-result="([^"]*)"', out)
        self.assertTrue(m, "page script did not finish")
        R = json.loads(html_lib.unescape(m.group(1)))
        self.assertNotIn("error", R, R.get("error"))
        return R

    def test_home_chart_and_view_data(self):
        self.approved(part_machine="Alpha part")
        self.approved(part_machine="Bravo part")
        html = self.client_for("admin").get("/").get_data(as_text=True)
        R = self.run_page(html, r"""
          var c = document.getElementById('trendChart'), ch = window.Chart && Chart.getChart(c);
          R.chart = !!ch;
          R.total = ch ? ch.data.datasets[0].data.reduce(function (a, b) { return a + b; }, 0) : -1;
          R.legend = ch ? ch.options.plugins.legend.display : null;
          R.colour = ch ? ch.data.datasets[0].backgroundColor : '';
          R.height = Math.round(c.getBoundingClientRect().height);
          var b = document.querySelector('[data-table-toggle]'), box = document.getElementById('trendData');
          R.hiddenBefore = box.hidden; b.click();
          R.hiddenAfter = box.hidden; R.expanded = b.getAttribute('aria-expanded'); R.text = b.textContent;
          b.click(); R.hiddenAgain = box.hidden;
        """ + OVERFLOW)
        self.assertTrue(R["chart"])
        self.assertEqual(R["total"], 2)
        self.assertFalse(R["legend"])                    # one series: no legend
        self.assertEqual(R["colour"], "#2563eb")
        self.assertGreater(R["height"], 150)
        self.assertTrue(R["hiddenBefore"])
        self.assertFalse(R["hiddenAfter"])
        self.assertEqual(R["expanded"], "true")
        self.assertEqual(R["text"], "Hide data")
        self.assertTrue(R["hiddenAgain"])
        self.assertLessEqual(R["overflow"], 0, R["wide"])

    def test_form_is_never_sent_twice(self):
        html = self.client_for("admin").get("/").get_data(as_text=True)
        R = self.run_page(html, r"""
          var f = document.createElement('form'); f.method = 'post'; f.action = '/nowhere';
          f.innerHTML = '<input name="a" value="1"><button type="submit" id="go">Go</button>';
          document.querySelector('main').appendChild(f);
          var log = [];
          window.addEventListener('submit', function (e) { log.push(e.defaultPrevented); e.preventDefault(); });
          f.requestSubmit(document.getElementById('go'));
          f.requestSubmit(document.getElementById('go'));       // second click / Enter
          await wait(30);
          R.first = log.slice(); R.spinner = document.getElementById('go').classList.contains('is-loading');
          AFPL.resetButtons(f);                                  // back button / download finished
          f.requestSubmit(); R.after = log.slice();
        """)
        self.assertEqual(R["first"], [False, True])     # the repeat is stopped
        self.assertTrue(R["spinner"])
        self.assertEqual(R["after"], [False, True, False])

    def test_photo_drop_box(self):
        html = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        R = self.run_page(html, r"""
          var zone = document.querySelector('.drop-zone'), inp = zone.querySelector('input[type=file]');
          inp.dispatchEvent(new DragEvent('dragenter', { bubbles: true }));
          R.lit = zone.classList.contains('drag');
          inp.dispatchEvent(new DragEvent('dragleave', { bubbles: true }));
          R.unlit = !zone.classList.contains('drag');
          var dt = new DataTransfer(); dt.items.add(new File(['%PDF'], 'sheet.pdf', { type: 'application/pdf' }));
          var bad = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
          inp.dispatchEvent(bad);
          R.refused = bad.defaultPrevented;
          R.toast = (document.querySelector('.app-toast .toast-msg') || {}).textContent || '';
          var dt2 = new DataTransfer(); dt2.items.add(new File(['x'], 'part.jpg', { type: 'image/jpeg' }));
          var good = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt2 });
          inp.dispatchEvent(good);
          R.accepted = !good.defaultPrevented;
          var r = inp.getBoundingClientRect(), z = zone.getBoundingClientRect();
          R.covers = Math.abs(r.width - z.width) < 4 && Math.abs(r.height - z.height) < 4;   // inside the 1.5 px border
        """)
        self.assertTrue(R["lit"])
        self.assertTrue(R["unlit"])
        self.assertTrue(R["refused"])
        self.assertEqual(R["toast"], "This file is not a valid photo (use JPG or PNG).")
        self.assertTrue(R["accepted"])
        self.assertTrue(R["covers"], "the whole box opens the file chooser")

    def test_register_date_filter_waits_for_a_full_year(self):
        self.approved(part_machine="Alpha part")
        html = self.client_for("admin").get("/register").get_data(as_text=True)
        R = self.run_page(html, r"""
          var form = document.getElementById('filterPanel'), sent = 0;
          form.requestSubmit = function () { sent++; };
          var d = document.getElementById('f_date_from');
          d.value = '0002-04-01'; d.dispatchEvent(new Event('change', { bubbles: true }));
          await wait(900); R.partYear = sent;
          d.value = '2026-04-01'; d.dispatchEvent(new Event('change', { bubbles: true }));
          await wait(900); R.fullYear = sent;
          form.querySelector('select[name=pillar]').dispatchEvent(new Event('change', { bubbles: true }));
          R.select = sent;
          R.sortable = document.querySelectorAll('thead .th-sort').length;
        """)
        self.assertEqual(R["partYear"], 0)
        self.assertEqual(R["fullYear"], 1)
        self.assertEqual(R["select"], 2)
        self.assertEqual(R["sortable"], 11)

    def test_no_sideways_scrolling_on_a_phone(self):
        self.approved(part_machine="A very long part and machine name for the phone screen check 1234567890")
        pages = [("admin", "/"), ("admin", "/register"), ("E1", "/kaizen/new"), ("admin", "/settings/"),
                 ("admin", "/settings/users"), ("H1", "/"), ("admin", "/approvals/"), ("E1", "/my")]
        for who, url in pages:
            with self.subTest(page=url, user=who):
                html = self.client_for(who).get(url, follow_redirects=True).get_data(as_text=True)
                R = self.run_page(html, OVERFLOW, phone=True)
                self.assertTrue(370 <= R["vw"] <= 390, R["vw"])     # 390 less any scrollbar
                self.assertLessEqual(R["overflow"], 0, R["wide"])


    DASH_SHIM = r"""
      var DATA = __DATA__;
      window.fetch = function (url) {
        var body = String(url).indexOf('version') >= 0 ? { v: DATA.version } : DATA;
        return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
      };
      try { localStorage.removeItem('afplDashHelp'); } catch (e) {}
      document.getElementById('refreshBtn').click();
      await wait(700);
    """

    def dashboard_page(self, body, phone=False):
        admin = self.client_for("admin")
        data = admin.get("/dashboard/data").get_data(as_text=True)
        html = admin.get("/dashboard").get_data(as_text=True)
        return self.run_page(html, self.DASH_SHIM.replace("__DATA__", data) + body, phone=phone)

    def test_dashboard_in_plain_words(self):
        self.approved(cost_saved=150000)
        self.approved(cost_saved=90000)
        self.set_targets()
        R = self.dashboard_page(r"""
          var g = Chart.getChart(document.getElementById('c_gauge'));
          R.gauge = g ? [g.config.type, g.options.circumference, g.data.datasets[0].data[0]] : null;
          var cu = Chart.getChart(document.getElementById('c_cumulative'));
          R.cumFill = cu ? cu.data.datasets[0].fill : null;
          R.verdict = document.getElementById('verdict').textContent;
          R.verdictHidden = document.getElementById('verdict').hidden;
          R.insights = [].map.call(document.querySelectorAll('#insights li'), function (li) { return li.textContent; });
          R.take = document.getElementById('w_dept_total').textContent;
          R.takeHidden = document.getElementById('w_dept_total').hidden;
          R.gaugeTake = document.getElementById('w_gauge').textContent;
          R.trend = document.getElementById('ks_total').className;
          var help = document.getElementById('dashHelp');
          R.helpShown = !help.hidden;
          document.getElementById('dashHelpClose').click();
          R.helpClosed = help.hidden;
          document.getElementById('tab_departments').click(); await wait(400);
          var b = Chart.getChart(document.getElementById('c_dept_bubble'));
          R.bubble = b ? [b.config.type, b.data.datasets[0].data.length, b.data.datasets[0].data[0].x, b.data.datasets[0].data[0].y] : null;
          R.bubbleTake = document.getElementById('w_dept_bubble').textContent;
          document.getElementById('tab_categories').click(); await wait(400);
          var r = Chart.getChart(document.getElementById('c_pqcdsm'));
          R.radar = r ? r.config.type : null;
          R.radarTake = document.getElementById('w_pqcdsm').textContent;
        """)
        self.assertEqual(R["gauge"], ["doughnut", 180, 40])          # 4 done of 10 due till now
        self.assertEqual(R["cumFill"], "origin")                     # light area under the running total
        self.assertEqual(R["verdict"], "Behind target")
        self.assertFalse(R["verdictHidden"])
        self.assertGreaterEqual(len(R["insights"]), 6)
        text = " | ".join(R["insights"])
        self.assertIn("2 kaizens approved in FY", text)
        self.assertIn("4 done against 10 planned (40%)", text)
        self.assertNotIn("leads with", text)          # only one department: nobody "leads"
        self.assertIn("Every ₹ 1 spent saves ₹ 240 a year", text)
        self.assertIn("1 person has implemented kaizens", text)
        self.assertIn("₹ 2.4 L a year", text)
        self.assertFalse(R["takeHidden"])
        self.assertIn("Core Shop leads with 2 kaizens", R["take"])
        self.assertIn("Done 4 against 10 planned till now", R["gaugeTake"])
        self.assertTrue(R["helpShown"])
        self.assertTrue(R["helpClosed"])
        self.assertEqual(R["bubble"], ["bubble", 1, 2, 240000])
        self.assertIn("Core Shop saves the most money", R["bubbleTake"])
        self.assertEqual(R["radar"], "radar")
        self.assertIn("Most kaizens improve", R["radarTake"])

    def test_dashboard_grid_and_target_chart(self):
        self.approved()
        self.approved()
        self.set_targets()
        R = self.dashboard_page(r"""
          var box = document.getElementById('c_dept_tree');
          R.rows = [].map.call(box.querySelectorAll('tbody tr th'), function (t) { return t.textContent.trim(); });
          R.cols = [].map.call(box.querySelectorAll('thead .dpm-pillar'), function (t) { return t.textContent.trim(); });
          var dot = box.querySelector('.dpm-dot');
          R.dot = dot ? [dot.textContent, dot.getAttribute('data-cell'), dot.getAttribute('data-pillar')] : null;
          R.foot = box.querySelector('tfoot .dpm-tot').textContent.trim();
          dot.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: 10, clientY: 10 }));
          R.hot = box.querySelectorAll('.is-hot').length;
          var t = Chart.getChart(document.getElementById('c_target'));
          R.sets = t.data.datasets.map(function (d) { return [d.label, d.stack, d.grouped]; });
          R.started = t.$d.started.slice(0, 1).concat([t.$d.started.indexOf(false) !== 0]);
          dot.click(); await wait(300);
          var f = document.getElementById('dashFilters').elements;
          R.filter = [f.cell.value, f.pillar.value];
        """)
        self.assertEqual(R["rows"], ["Core Shop"])
        self.assertEqual(R["cols"], ["JH"])
        self.assertEqual(R["dot"][0], "2")
        self.assertEqual(R["foot"], "2")
        self.assertGreater(R["hot"], 1)                       # row and column light up on hover
        self.assertEqual(R["sets"], [["Kaizens", "done", False], ["HD implemented", "done", False],
                                     ["Target", "target", False]])     # target bar behind the done bar
        self.assertEqual(R["started"], [True, True])         # April has started; this month too
        self.assertEqual(R["filter"], [R["dot"][1], R["dot"][2]])     # a click filters department + pillar

    def test_dashboard_fits_a_phone(self):
        self.approved()
        R = self.dashboard_page(OVERFLOW, phone=True)
        self.assertTrue(370 <= R["vw"] <= 390, R["vw"])
        self.assertLessEqual(R["overflow"], 0, R["wide"])

if __name__ == "__main__":
    unittest.main()
