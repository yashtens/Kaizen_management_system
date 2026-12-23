/* =====================================================================
   voice.js – Voice typing: speak instead of typing.  (one reusable utility)

   HOW TO USE IT ON A FIELD
     Add the attribute  data-voice  to any <textarea> or text <input>:
         <textarea name="remarks" data-voice></textarea>
     That is all. This script (loaded on every page by base.html) wraps the
     field, adds a microphone button inside it and handles everything else.
     Do NOT put data-voice on passwords, codes, numbers, dates or search boxes.
     Fields added to the page later: call  AFPL.voice.attach(element).

   WHAT THE EMPLOYEE DOES
     Click the microphone ("Click to speak"), speak, click again to stop.
     The words appear in the box while speaking. Text already in the box is
     kept: the words are added at the cursor, or at the end.
     Spoken language: English (en-IN), हिंदी (hi-IN) or मराठी (mr-IN) – chosen
     in the bar at the top of the kaizen form, or next to the microphone while
     it listens. Remembered on that computer / phone.

   ENGINE (free, no API key, nothing to install)
     The speech recognition built into Google Chrome and Microsoft Edge
     (Web Speech API: SpeechRecognition / webkitSpeechRecognition).
     - The browser itself sends the sound to Google (Chrome) or Microsoft (Edge)
       to turn it into text, so the device needs internet. The portal never
       receives, records or stores any sound – only the text typed into the box.
     - Browsers allow the microphone only on https:// or localhost. For
       http://<server>:5000 see docs/SETUP_GUIDE.md, "Voice typing".
     - An admin can switch voice typing off: Settings → Language / भाषा.
   ===================================================================== */
(function () {
  'use strict';

  var T = (window.AFPL && window.AFPL.t) || function (s, v) {
    return String(s).replace(/\{(\w+)\}/g, function (m, k) { return v && k in v ? v[k] : m; });
  };
  var Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  var LANGS = [['en-IN', 'English', 'en'], ['hi-IN', 'हिंदी', 'hi'], ['mr-IN', 'मराठी', 'mr']];
  var STORE_KEY = 'afplVoiceLang';
  var SILENCE_MS = 12000;            // stop by itself after this long without speech
  var MAX_MS = 5 * 60 * 1000;        // never listen longer than 5 minutes in one go
  // Android Chrome repeats earlier words when "continuous" is on, so there we
  // listen phrase by phrase and restart after each one.
  var ANDROID = /Android/i.test(navigator.userAgent);

  var active = null;                 // the box that is listening right now
  var started = false;               // page-wide listeners added once

  /* ---------- spoken language ---------- */
  function langCodes() { return LANGS.map(function (l) { return l[0]; }); }
  function langName(code) {
    for (var i = 0; i < LANGS.length; i++) if (LANGS[i][0] === code) return LANGS[i][1];
    return code;
  }
  function getLang() {
    try {
      var s = localStorage.getItem(STORE_KEY);
      if (langCodes().indexOf(s) >= 0) return s;
    } catch (e) { /* private mode */ }
    return window.AFPL_LANG === 'hi' ? 'hi-IN' : 'en-IN';
  }
  function setLang(code) {
    if (langCodes().indexOf(code) < 0) return;
    try { localStorage.setItem(STORE_KEY, code); } catch (e) { /* ignore */ }
    markLangButtons();
    document.querySelectorAll('.mic-btn').forEach(function (b) {
      if (!b.classList.contains('is-on')) b.title = idleLabel();
    });
    if (active) {                    // switch straight away: restart in the new language
      var f = active.field;
      stop(true);
      start(f);
    }
  }
  function markLangButtons() {
    var cur = getLang();
    document.querySelectorAll('[data-voice-lang]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.getAttribute('data-voice-lang') === cur ? 'true' : 'false');
    });
  }
  function idleLabel() { return T('Click to speak') + ' · ' + langName(getLang()); }

  /* ---------- text clean-up ---------- */
  // A few spoken punctuation words, so people who cannot type can still end a sentence.
  var SPOKEN = {
    'en': [[/\s*\bfull stop\b/gi, '.'], [/\s*\bcomma\b/gi, ','], [/\s*\bquestion mark\b/gi, '?'],
           [/\s*\bnew line\b\s*/gi, '\n']],
    'hi': [[/\s*पूर्ण\s?विराम/g, '।'], [/\s*अल्प\s?विराम/g, ','], [/\s*प्रश्न\s?चिह्न/g, '?'],
           [/\s*नई\s(?:लाइन|पंक्ति)\s*/g, '\n']],
    'mr': [[/\s*पूर्ण\s?विराम/g, '.'], [/\s*स्वल्प\s?विराम/g, ','], [/\s*प्रश्न\s?चिन्ह/g, '?'],
           [/\s*नवीन\s(?:ओळ|लाइन)\s*/g, '\n']]
  };
  function tidy(text, lang, multiline) {
    var t = String(text || '').replace(/\s+/g, ' ').trim();
    (SPOKEN[lang.slice(0, 2)] || []).forEach(function (p) { t = t.replace(p[0], p[1]); });
    if (!multiline) t = t.replace(/\n/g, ' ');
    return t.replace(/[ \t]+\n/g, '\n').replace(/\n[ \t]+/g, '\n');
  }
  function capitalise(t, before) {
    // New sentence (empty box or after . ? ! or a new line): start with a capital letter.
    if (/^$|[.?!।]\s*$|\n\s*$/.test(before)) return t.charAt(0).toUpperCase() + t.slice(1);
    return t;
  }
  function join(a, b) {
    if (!a) return b;
    if (!b) return a;
    if (/^[.,?!।\n]/.test(b) || /\n$/.test(a)) return a + b;
    return a + ' ' + b;
  }

  /* ---------- status line under the box ---------- */
  function statusEl(field) {
    var wrap = field.closest('.voice-field');
    var el = wrap.nextElementSibling;
    if (!el || !el.classList.contains('voice-status')) {
      el = document.createElement('div');
      el.className = 'voice-status';
      el.setAttribute('role', 'status');
      el.setAttribute('aria-live', 'polite');
      wrap.insertAdjacentElement('afterend', el);
    }
    return el;
  }
  // kind: '' | 'on' (listening, shows the language choice) | 'err'
  function status(field, msg, kind) {
    var el = statusEl(field);
    el.className = 'voice-status' + (kind ? ' ' + kind : '');
    el.textContent = '';
    el.hidden = !msg;
    if (!msg) return;
    var txt = document.createElement('span');
    txt.className = 'voice-status-text';
    txt.textContent = msg;
    el.appendChild(txt);
    if (kind === 'on') {
      // language choice right next to the microphone while it listens
      var g = document.createElement('span');
      g.className = 'voice-status-langs';
      g.setAttribute('role', 'group');
      g.setAttribute('aria-label', T('Language you will speak'));
      LANGS.forEach(function (l) {
        var b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('data-voice-lang', l[0]);
        b.setAttribute('lang', l[2]);
        b.textContent = l[1];
        b.addEventListener('click', function () { setLang(l[0]); });
        g.appendChild(b);
      });
      el.appendChild(g);
      markLangButtons();
    }
  }

  function errorText(code) {
    switch (code) {
      case 'unsupported':
        return T('Voice typing works in Google Chrome or Microsoft Edge. Please open the portal in one of them.');
      case 'insecure':
        return T('This computer does not allow the microphone for the portal yet. Please ask the admin to switch on voice typing for this computer.');
      case 'not-allowed':
      case 'service-not-allowed':
        return window.isSecureContext
          ? T('The microphone is blocked. Allow the microphone for this site in the browser (lock icon next to the address), then try again.')
          : errorText('insecure');
      case 'audio-capture': return T('No microphone found. Plug in a microphone or headset and try again.');
      case 'network': return T('Voice typing needs internet. Please check the connection, or type instead.');
      case 'language-not-supported': return T('This browser cannot listen in the chosen language. Choose another language above.');
      case 'no-speech': return T('Nothing was heard. Tap the microphone and speak clearly, close to the device.');
      default: return T('Voice typing stopped. Tap the microphone to try again.');
    }
  }
  function problem() {
    if (!Rec) return 'unsupported';
    if (!window.isSecureContext) return 'insecure';
    return '';
  }

  /* ---------- writing the words into the box ---------- */
  function render(st, interim) {
    var f = st.field;
    var spoken = join(st.finalText, interim);
    var head = st.before, tail = st.after;
    var sep = head && spoken && !/[\s\n]$/.test(head) && !/^[.,?!।\n]/.test(spoken) ? ' ' : '';
    var sepAfter = tail && spoken && !/^[\s.,?!।]/.test(tail) ? ' ' : '';
    var max = parseInt(f.getAttribute('maxlength'), 10) || 0;
    var room = max ? max - head.length - sep.length - sepAfter.length - tail.length : Infinity;
    if (spoken.length > room) {
      spoken = spoken.slice(0, Math.max(0, room));
      st.full = true;
    }
    f.value = head + (spoken ? sep + spoken + sepAfter : '') + tail;
    var caret = head.length + (spoken ? sep.length + spoken.length : 0);
    try { f.setSelectionRange(caret, caret); } catch (e) { /* not focusable */ }
    st.caret = caret;
    f.dispatchEvent(new Event('input', { bubbles: true }));   // counters, unsaved-changes warning
    if (st.full) {
      status(f, T('The box is full. Voice typing stopped.'), 'err');
      stop(false, true);
    }
  }

  /* ---------- start / stop ---------- */
  function setButton(field, on) {
    var wrap = field.closest('.voice-field');
    var b = wrap && wrap.querySelector('.mic-btn');
    if (!b) return;
    b.classList.toggle('is-on', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    var label = on ? T('Click to stop') : idleLabel();
    b.setAttribute('aria-label', on ? label : T('Click to speak'));
    b.title = label;
    wrap.classList.toggle('is-listening', on);
  }

  function newSession(st) {
    // Each recognition session writes at the current cursor place.
    var v = st.field.value;
    var pos = typeof st.caret === 'number' ? st.caret : v.length;
    st.before = v.slice(0, pos);
    st.after = v.slice(pos);
    st.finalText = '';

    var r = new Rec();
    r.lang = st.lang;
    r.continuous = !ANDROID;
    r.interimResults = true;
    r.maxAlternatives = 1;
    st.rec = r;

    r.onresult = function (e) {
      if (active !== st || st.rec !== r) return;
      var interim = '';
      for (var i = e.resultIndex; i < e.results.length; i++) {
        var res = e.results[i];
        var txt = res[0] && res[0].transcript || '';
        if (res.isFinal) {
          var piece = tidy(txt, st.lang, st.multiline);
          if (piece) {
            piece = capitalise(piece, st.before + st.finalText);
            st.finalText = join(st.finalText, piece);
          }
        } else {
          interim += txt;
        }
      }
      st.heard = Date.now();
      interim = tidy(interim, st.lang, st.multiline);
      if (interim) interim = capitalise(interim, st.before + st.finalText);
      st.everHeard = st.everHeard || !!(st.finalText || interim);
      render(st, interim);
    };
    r.onerror = function (e) {
      if (active !== st || st.rec !== r) return;
      var code = e && e.error;
      if (code === 'aborted') return;
      if (code === 'no-speech') return;            // decided in onend (keeps listening a while)
      st.fatal = code || 'error';
    };
    r.onend = function () {
      if (active !== st || st.rec !== r) return;
      var now = Date.now();
      if (st.fatal) {
        status(st.field, errorText(st.fatal), 'err');
        finish(st);
      } else if (st.wanted && now - st.heard < SILENCE_MS && now - st.started < MAX_MS) {
        try { newSession(st); st.rec.start(); } catch (err) { finish(st); }
      } else {
        if (st.wanted && !st.everHeard) status(st.field, errorText('no-speech'), 'err');
        else if (st.wanted) status(st.field, T('Stopped after a pause. Tap the microphone to speak more.'), '');
        finish(st);
      }
    };
  }

  function start(field) {
    if (active) stop(true);
    var p = problem();
    if (p) {                          // typing still works; just explain why the microphone cannot
      status(field, errorText(p), 'err');
      return;
    }
    var st = {
      field: field,
      lang: getLang(),
      multiline: field.tagName === 'TEXTAREA',
      wanted: true,
      started: Date.now(),
      heard: Date.now(),
      caret: document.activeElement === field ? field.selectionEnd : field.value.length
    };
    active = st;
    newSession(st);
    try {
      st.rec.start();                 // the browser asks "Allow microphone?" the first time
    } catch (e) {
      active = null;
      status(field, errorText('error'), 'err');
      return;
    }
    setButton(field, true);
    status(field, T('Listening…'), 'on');
  }

  function finish(st) {
    if (active === st) active = null;
    setButton(st.field, false);
  }

  // quiet = say nothing; keepMsg = leave the message under the box as it is
  function stop(quiet, keepMsg) {
    var st = active;
    if (!st) return;
    st.wanted = false;
    active = null;
    try { st.rec.stop(); } catch (e) { /* already stopped */ }
    setButton(st.field, false);
    if (keepMsg) return;
    status(st.field, quiet ? '' : T('Microphone stopped'), '');
  }

  /* ---------- set-up ---------- */
  var MIC_SVG = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    '<path d="M12 19v3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><rect x="9" y="2" width="6" height="13" rx="3"/></svg>';

  // Put the field in a .voice-field wrapper (templates may already have done it).
  function ensureWrap(field) {
    var p = field.parentElement;
    if (p && p.classList.contains('voice-field')) return p;
    var wrap = document.createElement('div');
    wrap.className = 'voice-field voice-auto';
    // outer spacing (mb-3, mt-2 …) belongs to the wrapper, so the button lines up with the box
    Array.prototype.slice.call(field.classList).forEach(function (c) {
      if (/^m[tbsexy]?-(\d|auto)$/.test(c)) { field.classList.remove(c); wrap.classList.add(c); }
    });
    field.parentNode.insertBefore(wrap, field);
    wrap.appendChild(field);
    return wrap;
  }

  function attach(field) {
    if (!field || field.getAttribute('data-voice') === 'off' || field.dataset.voiceReady) return;
    if (field.tagName === 'INPUT' && !/^(text|)$/i.test(field.getAttribute('type') || '')) return;  // never passwords etc.
    field.dataset.voiceReady = '1';
    var wrap = ensureWrap(field);
    if (field.tagName === 'INPUT' || (field.offsetHeight && field.offsetHeight < 60)) wrap.classList.add('voice-compact');
    if (!field.id) field.id = 'vf' + Math.random().toString(36).slice(2, 9);
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'mic-btn';
    b.innerHTML = MIC_SVG;
    b.setAttribute('aria-pressed', 'false');
    b.setAttribute('aria-label', T('Click to speak'));
    b.title = idleLabel();
    b.setAttribute('aria-controls', field.id);
    field.classList.add('has-mic');
    b.addEventListener('click', function () {
      if (active && active.field === field) stop(false);
      else start(field);
    });
    wrap.appendChild(b);
    // Typing by hand while listening: stop, so the two do not fight over the text.
    field.addEventListener('keydown', function (e) {
      if (active && active.field === field && e.key && e.key.length === 1) stop(true);
    });
  }

  function initBar(bar) {
    bar.hidden = false;
    var p = problem();
    var msg = bar.querySelector('[data-voice-msg]');
    if (p && msg) { msg.textContent = errorText(p); msg.hidden = false; }
    bar.classList.toggle('is-off', !!p);
    bar.querySelectorAll('[data-voice-lang]').forEach(function (b) {
      b.disabled = p === 'unsupported';
      b.addEventListener('click', function () { setLang(b.getAttribute('data-voice-lang')); });
    });
    markLangButtons();
  }

  function init() {
    var fields = document.querySelectorAll('textarea[data-voice], input[data-voice]');
    if (!fields.length) return;
    var bar = document.getElementById('voiceBar');
    if (bar) initBar(bar);
    fields.forEach(attach);
    if (started) return;
    started = true;
    // Stop listening when the form is sent, the page is left or Esc is pressed.
    document.addEventListener('submit', function () { stop(true, true); }, true);
    document.addEventListener('visibilitychange', function () { if (document.hidden) stop(true); });
    window.addEventListener('pagehide', function () { stop(true); });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && active) stop(false);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  window.AFPL = window.AFPL || {};
  window.AFPL.voice = {
    attach: attach,                   // for fields added to the page later
    start: start, stop: stop, getLang: getLang, setLang: setLang,
    isListening: function () { return !!active; }
  };
})();
