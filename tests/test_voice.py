# -*- coding: utf-8 -*-
"""
Voice typing (speak instead of typing) – static/js/voice.js.

Server side: which fields get a microphone (and which never do), the admin
on/off switch, and that text written by voice (Hindi / Marathi) saves normally.

Browser side (when Google Chrome or Microsoft Edge can run headless): real
portal pages run with a fake speech engine, and the tests check that spoken
words land in the right box, at the right place, in the chosen language,
within the length limit – and that the page explains itself when the browser
has no speech recognition.
"""
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import test_smoke

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "kaizen", "static").replace("\\", "/")
BROWSER_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

KAIZEN_TEXTAREAS = ["idea", "before_text", "countermeasure", "after_text", "bench_mark", "target_text",
                    "benefit", "results_text", "root_cause", "sustain_what", "sustain_how"]
KAIZEN_LINES = ["why1", "why2", "why3", "why4", "why5",
                "equipment_name", "cell_name_text", "operation", "sustain_frequency", "theme_other"]
# Fields that must never get a microphone (codes, numbers, names, passwords, search boxes)
NEVER = {"emp_code", "password", "new_password", "initial_password", "name", "q", "who", "circle_no",
         "equipment_no", "cell_no", "loss_no", "reg_no", "registered_by", "team_members", "kaizen_type",
         "copy", "code", "sheet"}


def voice_fields(html):
    """id (or name) of every textarea / input that carries data-voice."""
    out = []
    for tag in re.findall(r"<(?:textarea|input)\b[^>]*>", html):
        if re.search(r"\sdata-voice\b", tag):
            m = re.search(r'\sid="([^"]+)"', tag) or re.search(r'\sname="([^"]+)"', tag)
            out.append(m.group(1))
    return out


def js_text(text, html):
    """True when the text is in the page, either as is or JSON-escaped (window.AFPL_T)."""
    return text in html or json.dumps(text)[1:-1] in html


class VoiceTypingTest(test_smoke.PortalTest):

    def submitted(self, emp="E1"):
        c = self.client_for(emp)
        c.post("/kaizen/new", data=self.form(action="submit"))
        conn = self.db()
        kid = conn.execute("SELECT MAX(id) FROM kaizens").fetchone()[0]
        conn.close()
        return kid

    def approved_with_correction(self):
        conn = self.db()
        e1 = conn.execute("SELECT id FROM users WHERE emp_code = 'E1'").fetchone()[0]
        kid = conn.execute(
            "INSERT INTO kaizens(cell_id, part_machine, idea, impl_date, month_key, fy, status, kaizen_no, "
            "created_by) VALUES (?, 'Part', 'Idea', '2025-05-05', '2025-05', '2526', 'Approved', "
            "'KZ-2526-0001', ?)", (self.cell, e1)).lastrowid
        conn.commit()
        conn.close()
        return kid

    # ---------------------------------------------------------------- where the microphone is
    def test_kaizen_form_fields(self):
        html = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        self.assertEqual(sorted(voice_fields(html)), sorted(KAIZEN_TEXTAREAS + KAIZEN_LINES))
        self.assertIn('id="voiceBar"', html)
        self.assertEqual(html.count("js/voice.js"), 1)          # loaded once, by base.html
        self.assertIn("Speak instead of typing", html)
        self.assertTrue(js_text("Click to speak", html))

    def test_approver_remarks_have_microphone(self):
        kid = self.submitted()
        coord = self.client_for("C1")
        view = coord.get(f"/kaizen/{kid}").get_data(as_text=True)
        self.assertIn("remarks", voice_fields(view))
        queue = coord.get("/approvals/").get_data(as_text=True)
        self.assertIn("remarks", voice_fields(queue))
        # reason for rejecting a correction request
        akid = self.approved_with_correction()
        self.client_for("E1").post(f"/kaizen/{akid}/correction", data={"request_text": "Wrong cost please fix"})
        queue = coord.get("/approvals/").get_data(as_text=True)
        self.assertEqual(voice_fields(queue).count("remarks"), 2)

    def test_correction_request_has_microphone(self):
        kid = self.approved_with_correction()
        r = self.client_for("E1").get(f"/kaizen/{kid}/correction")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertEqual(voice_fields(html), ["request_text"])
        self.assertIn('id="voiceBar"', html)

    def test_forgot_password_message_has_microphone_before_login(self):
        html = self.app.test_client().get("/forgot").get_data(as_text=True)
        self.assertEqual(voice_fields(html), ["note"])
        self.assertIn("js/voice.js", html)

    def test_never_on_codes_passwords_names_or_search(self):
        pages = [(None, "/login"), (None, "/forgot"), ("E1", "/kaizen/new"), ("E1", "/register"),
                 ("C1", "/approvals/"), ("admin", "/settings/users"), ("admin", "/settings/users/new"),
                 ("admin", "/settings/masters/cells"), ("admin", "/audit")]
        for who, url in pages:
            c = self.client_for(who) if who else self.app.test_client()
            r = c.get(url)
            self.assertEqual(r.status_code, 200, url)
            html = r.get_data(as_text=True)
            for tag in re.findall(r"<input\b[^>]*\sdata-voice\b[^>]*>", html):
                t = re.search(r'\stype="([^"]+)"', tag)
                self.assertTrue(t is None or t.group(1) == "text", (url, tag))
            bad = NEVER & set(voice_fields(html))
            self.assertFalse(bad, (url, bad))

    def test_hindi_page_sends_hindi_texts(self):
        html = self.client_for("E1").get("/kaizen/new?lang=hi").get_data(as_text=True)
        self.assertIn("लिखने की जगह बोलिए", html)
        self.assertTrue(js_text("बोलने के लिए क्लिक करें", html))
        self.assertTrue(js_text("माइक बंद हो गया", html))

    def test_voice_static_file_served(self):
        r = self.client_for("E1").get("/static/js/voice.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"webkitSpeechRecognition", r.data)
        r.close()

    # ---------------------------------------------------------------- admin switch
    def test_admin_can_switch_off_and_on(self):
        kid = self.submitted()
        admin = self.client_for("admin")
        r = admin.post("/settings/language", data={"form": "voice"})          # switch unticked = off
        self.assertEqual(r.status_code, 302)
        for c, url in ((self.client_for("E1"), "/kaizen/new"), (self.client_for("C1"), "/approvals/"),
                       (self.client_for("C1"), f"/kaizen/{kid}"), (self.app.test_client(), "/forgot")):
            html = c.get(url).get_data(as_text=True)
            self.assertEqual(voice_fields(html), [], url)
            self.assertNotIn("js/voice.js", html, url)
            self.assertNotIn('id="voiceBar"', html, url)
        # the default-language form next to it does not touch voice typing
        admin.post("/settings/language", data={"default_language": "en"})
        self.assertEqual(voice_fields(self.client_for("E1").get("/kaizen/new").get_data(as_text=True)), [])

        admin.post("/settings/language", data={"form": "voice", "voice_typing": "1"})
        html = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        self.assertEqual(len(voice_fields(html)), len(KAIZEN_TEXTAREAS + KAIZEN_LINES))
        conn = self.db()
        n = conn.execute("SELECT COUNT(*) FROM audit_log WHERE entity_id = 'voice_typing'").fetchone()[0]
        conn.close()
        self.assertEqual(n, 2)
        self.assertIn('id="voice_typing"', admin.get("/settings/language").get_data(as_text=True))

    def test_employee_cannot_switch_it(self):
        r = self.client_for("E1").post("/settings/language", data={"form": "voice"})
        self.assertIn(r.status_code, (302, 403))
        self.assertTrue(voice_fields(self.client_for("E1").get("/kaizen/new").get_data(as_text=True)))

    # ---------------------------------------------------------------- saving
    def test_spoken_hindi_and_marathi_text_saves(self):
        emp = self.client_for("E1")
        text = "मशीन बार-बार रुकती थी। मशीन वारंवार बंद पडत होती. Fixture बदलला."
        r = emp.post("/kaizen/new", data=self.form(action="submit", idea=text, why1="सेंसर खराब था",
                                                   operation="कोर मेकिंग"))
        self.assertEqual(r.status_code, 302)
        conn = self.db()
        row = conn.execute("SELECT idea, why1, operation FROM kaizens ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        self.assertEqual(tuple(row), (text, "सेंसर खराब था", "कोर मेकिंग"))


# ====================================================================== browser
_BROWSER = None


def browser():
    """First installed Chrome / Edge that can really run headless (an Edge half-way through an
    automatic update cannot), checked with a blank page. '' when none."""
    global _BROWSER
    if _BROWSER is not None:
        return _BROWSER
    _BROWSER = ""
    for exe in BROWSER_CANDIDATES:
        if not os.path.exists(exe):
            continue
        tmp = tempfile.mkdtemp()
        page = os.path.join(tmp, "probe.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write("<html><body>browser-ok</body></html>")
        try:
            out = subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run",
                                  f"--user-data-dir={os.path.join(tmp, 'p')}", "--dump-dom",
                                  "file:///" + page.replace("\\", "/")],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if "browser-ok" in out:
            _BROWSER = exe
            break
    return _BROWSER


MOCK = r"""<script>
window.__recs = [];
function MockRec() { this.lang = ''; this.continuous = false; this.interimResults = false;
  this._res = []; this._on = false; window.__recs.push(this); }
MockRec.prototype.start = function () { if (this._on) throw new Error('already started'); this._on = true; };
MockRec.prototype.stop = function () { var s = this; if (!s._on) return; s._on = false;
  setTimeout(function () { if (s.onend) s.onend(); }, 0); };
MockRec.prototype.abort = MockRec.prototype.stop;
MockRec.prototype.emit = function (text, isFinal) {
  var last = this._res[this._res.length - 1], idx;
  var r = [{ transcript: text }]; r.isFinal = isFinal;
  if (last && !last.isFinal) { idx = this._res.length - 1; this._res[idx] = r; }
  else { idx = this._res.length; this._res.push(r); }
  if (this.onresult) this.onresult({ resultIndex: idx, results: this._res });
};
MockRec.prototype.fail = function (code) { if (this.onerror) this.onerror({ error: code }); this.stop(); };
MockRec.prototype.end = function () { this._on = false; if (this.onend) this.onend(); };
window.SpeechRecognition = MockRec; window.webkitSpeechRecognition = MockRec;
try { localStorage.removeItem('afplVoiceLang'); } catch (e) {}
</script>"""

NO_SPEECH = r"""<script>
try { window.SpeechRecognition = undefined; window.webkitSpeechRecognition = undefined; } catch (e) {}
</script>"""

HELPERS = r"""
  var R = {};
  var wait = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var last = function () { return window.__recs[window.__recs.length - 1]; };
  var field = function (sel) { return document.querySelector(sel); };
  var btn = function (sel) { return field(sel).closest('.voice-field').querySelector('.mic-btn'); };
  var msg = function (sel) { var n = field(sel).closest('.voice-field').nextElementSibling;
    return n && n.classList.contains('voice-status') ? n.querySelector('.voice-status-text').textContent : ''; };
"""


def driver(body):
    return ("<script>(async function () {" + HELPERS + "try { await wait(50);\n" + body +
            "\n} catch (e) { R.error = String(e && e.stack || e); }\n"
            "document.body.setAttribute('data-result', JSON.stringify(R)); })();</script>")


FORM_DRIVER = driver(r"""
    R.secure = window.isSecureContext;
    R.buttons = document.querySelectorAll('.mic-btn').length;
    R.fields = document.querySelectorAll('[data-voice]').length;
    R.barShown = !document.getElementById('voiceBar').hidden;
    R.tooltip = btn('#idea').title;

    var idea = field('#idea'); idea.value = '';
    btn('#idea').click(); await wait(20);
    R.lang1 = last().lang;
    R.pressed = btn('#idea').getAttribute('aria-pressed');
    R.listeningMsg = msg('#idea');
    R.langChips = field('#idea').closest('.voice-field').nextElementSibling.querySelectorAll('[data-voice-lang]').length;
    last().emit('fixture', false); await wait(5);
    R.interim = idea.value;
    last().emit('fixture changed to quick clamp', true);
    last().emit('full stop', true); await wait(5);
    R.final1 = idea.value;
    R.counter = idea.closest('.mb-3').querySelector('.char-count').textContent;
    btn('#idea').click(); await wait(20);
    R.listeningAfterStop = AFPL.voice.isListening();
    R.pressedAfterStop = btn('#idea').getAttribute('aria-pressed');
    R.stoppedMsg = msg('#idea');

    var ben = field('#benefit'); ben.value = 'Saves time';
    btn('#benefit').click(); await wait(20);
    last().emit('and money', true); await wait(5);
    R.benefit = ben.value;
    // the language choice next to the microphone: Marathi, straight away
    field('#benefit').closest('.voice-field').nextElementSibling.querySelector('[data-voice-lang="mr-IN"]').click();
    await wait(20);
    R.langMr = last().lang;
    R.stillOnBenefit = btn('#benefit').getAttribute('aria-pressed');
    last().emit('कोअर मेकिंग मध्ये वेळ वाचला', true); await wait(5);
    R.benefitMr = ben.value;

    // the bar at the top: Hindi; another box stops the first one
    document.querySelector('#voiceBar [data-voice-lang="hi-IN"]').click(); await wait(20);
    btn('#why1').click(); await wait(20);
    R.benefitOff = btn('#benefit').getAttribute('aria-pressed');
    R.lang2 = last().lang;
    last().emit('मशीन रुक गई पूर्ण विराम', true); await wait(5);
    R.why1 = field('#why1').value;
    R.stored = localStorage.getItem('afplVoiceLang');
    R.whyCompact = field('#why1').closest('.voice-field').classList.contains('voice-compact');
    AFPL.voice.stop(); await wait(20);

    // short text field (one line) works the same
    AFPL.voice.setLang('en-IN');
    var op = field('#operation'); op.value = '';
    btn('#operation').click(); await wait(20);
    last().emit('core making', true); await wait(5);
    R.operation = op.value;
    AFPL.voice.stop(); await wait(20);

    btn('#root_cause').click(); await wait(20);
    last().fail('network'); await wait(20);
    R.errMsg = msg('#root_cause');
    R.errOff = btn('#root_cause').getAttribute('aria-pressed');

    btn('#idea').click(); await wait(20);
    last().fail('not-allowed'); await wait(20);
    R.deniedMsg = msg('#idea');

    var w2 = field('#why2'); w2.value = 'x'.repeat(995);
    btn('#why2').click(); await wait(20);
    last().emit('hello world again and again', true); await wait(20);
    R.why2len = w2.value.length;
    R.fullStopped = !AFPL.voice.isListening();
    R.fullMsg = msg('#why2');

    var sh = field('#sustain_how'); sh.value = '';
    btn('#sustain_how').click(); await wait(20);
    var n0 = window.__recs.length;
    last().emit('first part', true); await wait(5);
    last().end(); await wait(20);
    R.restarted = window.__recs.length === n0 + 1 && AFPL.voice.isListening();
    last().emit('second part', true); await wait(5);
    R.restartText = sh.value;
    // typing by hand while it listens stops the microphone
    sh.dispatchEvent(new KeyboardEvent('keydown', { key: 'x', bubbles: true })); await wait(20);
    R.typingStops = !AFPL.voice.isListening();
""")

FORGOT_DRIVER = driver(r"""
    var f = field('#note');
    var wrap = f.closest('.voice-field');
    R.wrapped = !!wrap && wrap.classList.contains('voice-auto');
    R.marginMoved = wrap.classList.contains('mb-3') && !f.classList.contains('mb-3');
    R.compact = wrap.classList.contains('voice-compact');
    var b = wrap.querySelector('.mic-btn');
    var fr = f.getBoundingClientRect(), br = b.getBoundingClientRect();
    R.insideBox = br.top >= fr.top - 1 && br.bottom <= fr.bottom + 1 && br.right <= fr.right + 1;
    R.notOnCode = !field('#emp_code').closest('.voice-field');
    f.value = 'Mobile 98200';
    b.click(); await wait(20);
    if (window.__recs) { last().emit('core shop', true); await wait(5); }
    R.note = f.value;
""")

UNSUPPORTED_DRIVER = driver(r"""
    var f = field('#note');
    f.closest('.voice-field').querySelector('.mic-btn').click(); await wait(20);
    R.msg = msg('#note');
    R.listening = AFPL.voice.isListening();
    f.value = 'typed by hand';
    R.typingWorks = f.value === 'typed by hand' && !f.disabled && !f.readOnly;
""")

QUEUE_DRIVER = driver(r"""
    var f = field('.approve-card input[name="remarks"]');
    var wrap = f.closest('.voice-field');
    R.wrapped = !!wrap;
    R.width = Math.round(f.getBoundingClientRect().width);
    R.sameRowAsButton = Math.abs(wrap.getBoundingClientRect().top -
        wrap.parentElement.querySelector('.btn-success').getBoundingClientRect().top) < 30;
    wrap.querySelector('.mic-btn').click(); await wait(20);
    last().emit('photo is missing', true); await wait(5);
    R.value = f.value;
""")


class VoiceTypingBrowserTest(test_smoke.PortalTest):

    @classmethod
    def setUpClass(cls):
        if not browser():
            raise unittest.SkipTest("No Chrome / Edge that can run headless here – browser tests skipped")

    def run_page(self, html, body, engine=MOCK, width=1280):
        html = html.replace('"/static/', '"file:///' + STATIC + '/')
        # the link carries the file version (?v=...) so browsers can keep the file - see create_app
        found = re.search(r'<script src="file:///' + re.escape(STATIC) + r'/js/voice\.js(\?v=[0-9a-f]+)?"', html)
        self.assertIsNotNone(found, "voice.js script tag not found")
        tag = found.group(0)
        html = html.replace(tag, engine + tag, 1).replace("</body>", body + "</body>")
        page = os.path.join(self.tmp, "voice_page.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(html)
        out = subprocess.run(
            [browser(), "--headless=new", "--disable-gpu", "--no-first-run",
             f"--user-data-dir={tempfile.mkdtemp(dir=self.tmp)}", f"--window-size={width},900",
             "--virtual-time-budget=8000", "--dump-dom", "file:///" + page.replace("\\", "/")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120).stdout
        m = re.search(r'data-result="([^"]*)"', out)
        self.assertTrue(m, "page script did not finish")
        R = json.loads(html_lib.unescape(m.group(1)))
        self.assertNotIn("error", R, R.get("error"))
        return R

    def test_kaizen_form(self):
        R = self.run_page(self.client_for("E1").get("/kaizen/new").get_data(as_text=True), FORM_DRIVER)
        self.assertTrue(R["secure"])
        self.assertTrue(R["barShown"])
        self.assertEqual(R["buttons"], R["fields"])
        self.assertEqual(R["fields"], len(KAIZEN_TEXTAREAS + KAIZEN_LINES))
        self.assertEqual(R["tooltip"], "Click to speak · English")
        # English (India) by default for an English screen
        self.assertEqual(R["lang1"], "en-IN")
        self.assertEqual(R["pressed"], "true")
        self.assertEqual(R["listeningMsg"], "Listening…")
        self.assertEqual(R["langChips"], 3)
        # words show while speaking, then the final sentence with a capital and a full stop
        self.assertEqual(R["interim"], "Fixture")
        self.assertEqual(R["final1"], "Fixture changed to quick clamp.")
        self.assertTrue(R["counter"].startswith("31 /"), R["counter"])
        self.assertFalse(R["listeningAfterStop"])
        self.assertEqual(R["pressedAfterStop"], "false")
        self.assertEqual(R["stoppedMsg"], "Microphone stopped")
        # existing text is kept; speech is added after it
        self.assertEqual(R["benefit"], "Saves time and money")
        # Marathi chosen next to the microphone: restarts in Marathi and keeps the earlier words
        self.assertEqual(R["langMr"], "mr-IN")
        self.assertEqual(R["stillOnBenefit"], "true")
        self.assertEqual(R["benefitMr"], "Saves time and money कोअर मेकिंग मध्ये वेळ वाचला")
        # Hindi from the bar; only one box listens at a time; choice remembered
        self.assertEqual(R["benefitOff"], "false")
        self.assertEqual(R["lang2"], "hi-IN")
        self.assertEqual(R["why1"], "मशीन रुक गई।")
        self.assertEqual(R["stored"], "hi-IN")
        self.assertTrue(R["whyCompact"])
        self.assertEqual(R["operation"], "Core making")
        # errors are explained and the button goes back to normal
        self.assertIn("internet", R["errMsg"])
        self.assertEqual(R["errOff"], "false")
        self.assertIn("microphone is blocked", R["deniedMsg"])
        # never more than the box allows
        self.assertEqual(R["why2len"], 1000)
        self.assertTrue(R["fullStopped"])
        self.assertTrue(R["fullMsg"])
        # after a short pause it carries on listening, writing after the earlier words
        self.assertTrue(R["restarted"])
        self.assertEqual(R["restartText"], "First part second part")
        self.assertTrue(R["typingStops"])

    def test_any_field_with_data_voice_gets_a_microphone(self):
        R = self.run_page(self.app.test_client().get("/forgot").get_data(as_text=True), FORGOT_DRIVER, width=390)
        self.assertTrue(R["wrapped"])
        self.assertTrue(R["marginMoved"])
        self.assertTrue(R["compact"])
        self.assertTrue(R["insideBox"])
        self.assertTrue(R["notOnCode"])
        self.assertEqual(R["note"], "Mobile 98200 core shop")

    def test_browser_without_speech_recognition(self):
        R = self.run_page(self.app.test_client().get("/forgot").get_data(as_text=True), UNSUPPORTED_DRIVER,
                          engine=NO_SPEECH)
        self.assertIn("Google Chrome or Microsoft Edge", R["msg"])
        self.assertFalse(R["listening"])
        self.assertTrue(R["typingWorks"])

    def test_approval_queue_remarks(self):
        self.client_for("E1").post("/kaizen/new", data=self.form(action="submit"))
        html = self.client_for("H1").get("/approvals/").get_data(as_text=True)   # step 1: the HOD sees it first
        R = self.run_page(html, QUEUE_DRIVER)
        self.assertTrue(R["wrapped"])
        self.assertGreater(R["width"], 180)
        self.assertTrue(R["sameRowAsButton"])
        self.assertEqual(R["value"], "Photo is missing")


if __name__ == "__main__":
    unittest.main()
