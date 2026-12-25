/* AFPL Kaizen Portal - general browser helpers (no internet / no libraries needed). */
var AFPL = window.AFPL || {};

/* ---------- Language ----------
   base.html sends the texts of the chosen language in window.AFPL_T.
   Use AFPL.t('English text') everywhere instead of writing the text directly.
   {name} place-holders: AFPL.t('{n} selected', { n: 4 })  */
AFPL.t = function (text, vars) {
  var out = (window.AFPL_T && window.AFPL_T[text]) || text;
  if (vars) {
    out = out.replace(/\{(\w+)\}/g, function (m, k) { return vars[k] === undefined ? m : vars[k]; });
  }
  return out;
};
var T = AFPL.t;

/* ---------- Auto logout after X minutes without any touch/click/typing ---------- */
AFPL.startIdleLogout = function (minutes, logoutUrl) {
  var limit = minutes * 60 * 1000, last = Date.now();
  ['click', 'keydown', 'touchstart', 'scroll', 'mousemove'].forEach(function (ev) {
    document.addEventListener(ev, function () { last = Date.now(); }, { passive: true });
  });
  setInterval(function () {
    if (Date.now() - last > limit) { window.location.href = logoutUrl; }
  }, 30000);
};

/* ---------- Small helpers ---------- */
AFPL.esc = function (s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
};
var TOAST_ICO = {
  /* Lucide drawings (https://lucide.dev, ISC licence) – same set as templates/_icons.html */
  success: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  danger: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
  warning: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>'
};
/* Pop-up message in the top-right corner. html=true only for text we built ourselves. */
AFPL.toast = function (msg, type, opts) {
  type = type || 'info'; opts = opts || {};
  var stack = document.querySelector('.toast-stack');
  if (!stack) { stack = document.createElement('div'); stack.className = 'toast-stack'; stack.setAttribute('aria-live', 'polite'); document.body.appendChild(stack); }
  var t = document.createElement('div');
  t.className = 'alert alert-' + type + ' app-toast fade show';
  t.setAttribute('role', type === 'danger' ? 'alert' : 'status');
  t.innerHTML = '<svg class="ico toast-ico" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    (TOAST_ICO[type] || TOAST_ICO.info) + '</svg><div class="toast-msg"></div><button type="button" class="btn-close" aria-label="Close"></button>';
  var box = t.querySelector('.toast-msg');
  if (opts.html) box.innerHTML = msg; else box.textContent = msg;
  t.querySelector('.btn-close').addEventListener('click', function () { t.remove(); });
  stack.appendChild(t);
  var wait = opts.timeout === undefined ? (type === 'danger' || type === 'warning' ? 9000 : 5000) : opts.timeout;
  if (wait) setTimeout(function () { t.classList.remove('show'); setTimeout(function () { t.remove(); }, 200); }, wait);
  return t;
};

/* ---------- "Are you sure?" dialog for forms with data-confirm="message" ----------
   The message is read from the attribute (never put inside JavaScript code),
   so names with quotes or symbols are always safe.
   Optional: data-confirm-ok="Delete" (button text), data-confirm-tone="danger|success|primary". */
AFPL.confirm = function (msg, opts, done) {
  opts = opts || {};
  if (!window.bootstrap) { done(window.confirm(msg)); return; }
  var el = document.getElementById('confirmModal');
  if (!el) {
    el = document.createElement('div');
    el.className = 'modal fade'; el.id = 'confirmModal'; el.tabIndex = -1;
    el.setAttribute('aria-labelledby', 'confirmTitle'); el.setAttribute('aria-hidden', 'true');
    el.innerHTML = '<div class="modal-dialog modal-dialog-centered confirm-dialog"><div class="modal-content">' +
      '<div class="modal-body"><span class="soft-ico" id="confirmIco"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg></span>' +
      '<div><h2 class="h6 fw-bold mb-1" id="confirmTitle">' + AFPL.esc(T('Please confirm')) + '</h2><p class="mb-0 text-secondary" id="confirmMsg"></p></div></div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">' + AFPL.esc(T('Cancel')) + '</button>' +
      '<button type="button" class="btn" id="confirmOk">' + AFPL.esc(T('Yes, continue')) + '</button></div></div></div>';
    document.body.appendChild(el);
  }
  var tone = opts.tone || 'primary', ok = el.querySelector('#confirmOk'), answered = false;
  el.querySelector('#confirmMsg').textContent = msg;
  ok.textContent = opts.ok || T('Yes, continue');
  ok.className = 'btn btn-' + tone;
  el.querySelector('#confirmIco').className = 'soft-ico ' + ({ danger: 'red', success: 'green', warning: 'amber' }[tone] || '');
  var modal = bootstrap.Modal.getOrCreateInstance(el);
  var onOk = function () { answered = true; modal.hide(); };
  var onHidden = function () {
    ok.removeEventListener('click', onOk); el.removeEventListener('hidden.bs.modal', onHidden);
    done(answered);
  };
  ok.addEventListener('click', onOk);
  el.addEventListener('hidden.bs.modal', onHidden);
  el.addEventListener('shown.bs.modal', function f() { el.removeEventListener('shown.bs.modal', f); ok.focus(); });
  modal.show();
};
document.addEventListener('submit', function (e) {
  var form = e.target, msg = form && form.getAttribute && form.getAttribute('data-confirm');
  if (!msg) return;
  if (form._afplConfirmed) { form._afplConfirmed = false; return; }   // second pass after "Yes"
  e.preventDefault();
  var submitter = e.submitter;
  AFPL.confirm(msg, { ok: form.getAttribute('data-confirm-ok'), tone: form.getAttribute('data-confirm-tone') }, function (yes) {
    if (!yes) return;
    form._afplConfirmed = true;
    if (form.requestSubmit) form.requestSubmit(submitter && submitter.form === form ? submitter : undefined);
    else form.submit();
  });
}, true);

/* ---------- Button "working…" spinner after a form is sent ----------
   Runs after page scripts (bubbling on document), so forms whose sending was
   cancelled (confirm "No", browser checks, live filters) are left alone.
   A second Enter or click while the first send is on its way is stopped,
   so a kaizen, an approval or a login is never sent twice. */
document.addEventListener('submit', function (e) {
  var form = e.target;
  if (e.defaultPrevented || !form || (form.method || '').toLowerCase() !== 'post') return;
  if (form.dataset.sending === '1') { e.preventDefault(); return; }
  form.dataset.sending = '1';
  // Safety: if the page stays (e.g. a file download), make the form usable again
  setTimeout(function () { AFPL.resetButtons(form); }, 8000);
  var btn = e.submitter || form.querySelector('button[type=submit], button:not([type])');
  if (!btn || btn.classList.contains('is-loading')) return;
  // Add the spinner after the browser has read the clicked button's value
  setTimeout(function () {
    btn.classList.add('is-loading');
    btn.setAttribute('aria-busy', 'true');
    var s = document.createElement('span');
    s.className = 'spinner-border spinner-border-sm me-2 js-spin';
    s.setAttribute('aria-hidden', 'true');
    btn.insertBefore(s, btn.firstChild);
  }, 0);
});
AFPL.resetButtons = function (root) {
  root = root || document;
  if (root.dataset) delete root.dataset.sending;                       // root is a form
  root.querySelectorAll('form[data-sending]').forEach(function (f) { delete f.dataset.sending; });
  root.querySelectorAll('.btn.is-loading').forEach(function (b) {
    b.classList.remove('is-loading'); b.removeAttribute('aria-busy');
    var s = b.querySelector('.js-spin'); if (s) s.remove();
  });
};
window.addEventListener('pageshow', function () { AFPL.resetButtons(); });   // back button

/* ---------- Messages: success / info close by themselves after 5 s ---------- */
AFPL.initToasts = function () {
  document.querySelectorAll('.app-toast[data-autohide="1"]').forEach(function (t) {
    setTimeout(function () {
      t.classList.remove('show');
      setTimeout(function () { t.remove(); }, 200);
    }, 5000);
  });
};

/* ---------- Sidebar: collapse to icons on PCs (remembered) ---------- */
AFPL.initSidebar = function () {
  var btn = document.getElementById('sidebarMini');
  if (!btn) return;
  btn.addEventListener('click', function () {
    var mini = document.body.classList.toggle('sidebar-mini');
    btn.setAttribute('aria-label', mini ? T('Expand menu') : T('Collapse menu'));
    try { localStorage.setItem('afplSidebarMini', mini ? '1' : '0'); } catch (e) {}
  });
};

/* ---------- Numbers count up when the page opens ---------- */
AFPL.countUp = function () {
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  document.querySelectorAll('[data-count]').forEach(function (el) {
    var target = parseInt(el.getAttribute('data-count'), 10);
    if (!isFinite(target) || target <= 0) return;
    var start = null, dur = Math.min(900, 300 + target * 8);
    var step = function (ts) {
      if (!start) start = ts;
      var p = Math.min(1, (ts - start) / dur), eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased).toLocaleString('en-IN');
      if (p < 1) requestAnimationFrame(step);
    };
    el.textContent = '0';
    requestAnimationFrame(step);
  });
};

/* ---------- Global search (Ctrl+K): pages + approved kaizens ---------- */
AFPL.initSearch = function () {
  var modalEl = document.getElementById('searchModal'), input = document.getElementById('searchInput');
  var list = document.getElementById('searchResults'), opener = document.getElementById('searchOpen');
  if (!modalEl || !input || !window.bootstrap) return;
  var modal = new bootstrap.Modal(modalEl), body = document.body;
  var pages = Array.prototype.map.call(document.querySelectorAll('.sidebar .nav-link, .sidebar-cta a'), function (a) {
    return { title: a.textContent.replace(/\s+\d+\s*$/, '').trim(), url: a.getAttribute('href') };
  });
  var active = -1, req = 0;

  function esc(s) { return String(s || '').replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  var ICO_PAGE = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></svg>';
  var ICO_KZ = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>';

  function draw(pageHits, kaizens, loading) {
    var h = '';
    if (pageHits.length) {
      h += '<li class="sr-head">' + AFPL.esc(T('Pages')) + '</li>';
      pageHits.forEach(function (p) { h += '<li><a role="option" href="' + esc(p.url) + '"><span class="sr-ico">' + ICO_PAGE + '</span><span>' + esc(p.title) + '</span></a></li>'; });
    }
    if (kaizens.length) {
      h += '<li class="sr-head">' + AFPL.esc(T('Approved kaizens')) + '</li>';
      kaizens.forEach(function (k) {
        var url = body.dataset.kaizenUrl.replace(/0$/, String(k.id));
        h += '<li><a role="option" href="' + esc(url) + '"><span class="sr-ico">' + ICO_KZ + '</span><span>' + esc(k.kaizen_no || ('#' + k.id)) +
             '<small>' + esc(k.part_machine) + (k.cell ? ' · ' + esc(k.cell) : '') + '</small></span></a></li>';
      });
    }
    if (!h) h = '<li class="sr-empty">' + AFPL.esc(loading ? T('Searching…') : (input.value.trim().length < 2 ? T('Type at least 2 letters') : T('Nothing found'))) + '</li>';
    list.innerHTML = h;
    active = -1;
    move(list.querySelector('a') ? 1 : 0);
  }
  function move(delta) {
    var items = list.querySelectorAll('a');
    if (!items.length) return;
    active = Math.max(0, Math.min(items.length - 1, active + delta));
    items.forEach(function (a, i) { a.classList.toggle('active', i === active); a.setAttribute('aria-selected', i === active); });
    items[active].scrollIntoView({ block: 'nearest' });
  }
  var run = AFPL.debounce(function () {
    var q = input.value.trim(), ql = q.toLowerCase(), mine = ++req;
    var pageHits = pages.filter(function (p) { return !ql || p.title.toLowerCase().indexOf(ql) >= 0; }).slice(0, ql ? 4 : 8);
    if (q.length < 2) { draw(pageHits, [], false); return; }
    draw(pageHits, [], true);
    fetch(body.dataset.searchUrl + '?q=' + encodeURIComponent(q), { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : []; })
      .then(function (rows) { if (mine === req) draw(pageHits, rows.slice(0, 8), false); })
      .catch(function () { if (mine === req) draw(pageHits, [], false); });
  }, 200);

  input.addEventListener('input', run);
  input.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (e.key === 'Enter') { var a = list.querySelectorAll('a')[active]; if (a) { e.preventDefault(); window.location.href = a.href; } }
  });
  modalEl.addEventListener('shown.bs.modal', function () { input.focus(); input.select(); run(); });
  if (opener) opener.addEventListener('click', function () { modal.show(); });
  document.addEventListener('keydown', function (e) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target.tagName || '')) || e.target.isContentEditable;
    if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); modal.show(); }
    else if (e.key === '/' && !typing) { e.preventDefault(); modal.show(); }
  });
};

/* ---------- Table rows that open a page (tr data-href) ----------
   Click or Enter opens; Ctrl/middle click opens a new tab; links and buttons inside work as normal. */
AFPL.initRowLinks = function () {
  document.querySelectorAll('tr[data-href]').forEach(function (tr) { if (!tr.hasAttribute('tabindex')) tr.tabIndex = 0; });
  var go = function (e, tr) {
    if (e.ctrlKey || e.metaKey || e.button === 1) window.open(tr.dataset.href, '_blank');
    else window.location.href = tr.dataset.href;
  };
  document.addEventListener('click', function (e) {
    var tr = e.target.closest && e.target.closest('tr[data-href]');
    if (!tr || e.target.closest('a, button, input, select, textarea, label')) return;
    if (window.getSelection && String(window.getSelection()).length) return;      // user is selecting text
    go(e, tr);
  });
  document.addEventListener('auxclick', function (e) {
    var tr = e.button === 1 && e.target.closest && e.target.closest('tr[data-href]');
    if (tr && !e.target.closest('a')) go(e, tr);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && e.target.matches && e.target.matches('tr[data-href]')) go(e, e.target);
  });
};

/* ---------- Filter forms that apply straight away (form[data-live-filter]) ---------- */
AFPL.initLiveFilters = function () {
  document.querySelectorAll('form[data-live-filter]').forEach(function (form) {
    var go = function () { if (form.requestSubmit) form.requestSubmit(); else form.submit(); };
    form.addEventListener('change', function (e) {
      if (e.target.tagName === 'SELECT') { go(); return; }
      if (e.target.type === 'date') {
        // A date typed with the keyboard is "complete" after each digit of the year:
        // wait for a real year and a short pause, so the page does not reload mid-typing.
        var v = e.target.value, y = parseInt(v.slice(0, 4), 10);
        if (v && !(y >= 2000)) return;
        clearTimeout(form._afplDateT);
        form._afplDateT = setTimeout(go, 600);
      }
    });
  });
};

/* ---------- "View data" button: show / hide the table behind a chart ----------
   <button data-table-toggle aria-controls="tableBoxId" aria-expanded="false"> */
AFPL.initDataToggles = function () {
  document.querySelectorAll('[data-table-toggle]').forEach(function (btn) {
    var box = document.getElementById(btn.getAttribute('aria-controls'));
    if (!box) return;
    btn.addEventListener('click', function () {
      var open = box.hidden;
      box.hidden = !open;
      btn.setAttribute('aria-expanded', String(open));
      btn.textContent = open ? T('Hide data') : T('View data');
    });
  });
};

/* ---------- Bar chart of one count per month (Home). Needs Chart.js on the page. ----------
   data = {labels, titles, values, months, url, name}. Clicking a bar opens that month in the Register.
   One series: no legend; the hover box and the "View data" table give the exact numbers. */
AFPL.monthBars = function (canvas, data) {
  if (!canvas || !window.Chart) return null;
  var css = getComputedStyle(document.documentElement);
  var tok = function (name, dflt) { return (css.getPropertyValue(name) || '').trim() || dflt; };
  var BAR = tok('--primary', '#2563eb'), BAR_HOVER = tok('--primary-hover', '#1d4ed8');
  var INK = tok('--text', '#0f172a'), INK2 = tok('--muted', '#64748b');
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  var open = function (i) {
    if (!data.months || !data.months[i]) return;
    location.href = data.url + (data.url.indexOf('?') < 0 ? '?' : '&') + 'month=' + encodeURIComponent(data.months[i]);
  };
  return new Chart(canvas, {
    type: 'bar',
    data: { labels: data.labels, datasets: [{
      label: data.name, data: data.values, backgroundColor: BAR, hoverBackgroundColor: BAR_HOVER,
      maxBarThickness: 24, borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: 'bottom' }] },
    options: {
      responsive: true, maintainAspectRatio: false,
      animation: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? false : { duration: 400 },
      layout: { padding: { top: 6 } },
      plugins: {
        legend: { display: false },
        tooltip: { backgroundColor: INK, padding: 10, cornerRadius: 6, displayColors: false,
          callbacks: { title: function (items) { return data.titles[items[0].dataIndex]; } } }
      },
      scales: {
        x: { grid: { display: false }, border: { color: '#cbd5e1' }, ticks: { color: INK2, font: { size: 12 } } },
        y: { beginAtZero: true, grid: { color: '#edf1f5' }, border: { display: false },
             ticks: { color: INK2, precision: 0, font: { size: 12 }, maxTicksLimit: 6 } }
      },
      onHover: function (e, els) { e.native.target.style.cursor = els.length ? 'pointer' : 'default'; },
      onClick: function (e, els) { if (els.length) open(els[0].index); }
    }
  });
};

/* ---------- Instant search inside a table: <input data-table-search="#tableId"> ---------- */
AFPL.initTableSearch = function () {
  document.querySelectorAll('[data-table-search]').forEach(function (inp) {
    var table = document.querySelector(inp.getAttribute('data-table-search'));
    if (!table) return;
    var out = inp.getAttribute('data-count-target') && document.querySelector(inp.getAttribute('data-count-target'));
    var empty = document.createElement('tr');
    empty.className = 'row-hidden';
    empty.innerHTML = '<td colspan="99" class="text-center text-muted py-4">Nothing matches “<span></span>”</td>';
    table.tBodies[0].appendChild(empty);
    var run = function () {
      var q = inp.value.trim().toLowerCase(), shown = 0;
      Array.prototype.forEach.call(table.tBodies[0].rows, function (tr) {
        if (tr === empty || tr.hasAttribute('data-no-search')) return;
        var hit = !q || tr.textContent.toLowerCase().indexOf(q) >= 0 ||
                  Array.prototype.some.call(tr.querySelectorAll('input:not([type=hidden])'), function (i) { return i.value.toLowerCase().indexOf(q) >= 0; });
        tr.classList.toggle('row-hidden', !hit);
        if (hit) shown++;
      });
      empty.querySelector('span').textContent = inp.value.trim();
      empty.classList.toggle('row-hidden', shown > 0 || !q);
      if (out) out.textContent = shown;
    };
    inp.addEventListener('input', run);
    inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !inp.name) e.preventDefault();          // named box = Enter searches the server too
      if (e.key === 'Escape') { inp.value = ''; run(); }
    });
    if (inp.value) run();
  });
};

/* ---------- Character counter for every text box with a max length ---------- */
AFPL.initCounters = function () {
  document.querySelectorAll('.app-content textarea[maxlength]').forEach(function (ta) {
    var max = parseInt(ta.getAttribute('maxlength'), 10);
    if (!max || ta.dataset.counter === 'off') return;
    var c = document.createElement('div');
    c.className = 'char-count'; c.setAttribute('aria-live', 'polite');
    ta.insertAdjacentElement('afterend', c);
    var upd = function () {
      var n = ta.value.length;
      c.textContent = n.toLocaleString('en-IN') + ' / ' + max.toLocaleString('en-IN');
      c.classList.toggle('near', n >= max * 0.85 && n < max);
      c.classList.toggle('full', n >= max);
    };
    ta.addEventListener('input', upd); upd();
  });
};

/* ---------- Passwords: Show/Hide button and a strength bar ----------
   <input type=password data-pw> adds Show/Hide; data-pw-strength also adds the bar. */
AFPL.passwordScore = function (pw, avoid) {
  if (!pw) return 0;
  var s = 0;
  if (pw.length >= 6) s++;
  if (pw.length >= 10) s++;
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) s++;
  if (/\d/.test(pw)) s++;
  if (/[^A-Za-z0-9]/.test(pw)) s++;
  if (/^(.)\1+$/.test(pw) || /^(123456|password|aakar|afpl|qwerty)/i.test(pw) || (avoid && pw.toLowerCase() === avoid.toLowerCase())) s = Math.min(s, 1);
  if (pw.length < 6) s = Math.min(s, 1);
  return Math.max(1, Math.min(4, s));          // anything typed is at least "Weak"
};
AFPL.initPasswords = function () {
  document.querySelectorAll('input[data-pw]').forEach(function (inp) {
    if (inp.parentElement.classList.contains('pw-wrap')) return;      // already done (e.g. page has its own toggle)
    var outer = document.createElement('div'), wrap = document.createElement('div');
    var mb = (inp.className.match(/\bmb-\d\b/) || [''])[0];
    outer.className = mb; wrap.className = 'pw-wrap';
    if (mb) inp.classList.remove(mb);
    inp.parentNode.insertBefore(outer, inp); outer.appendChild(wrap); wrap.appendChild(inp);
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'pw-toggle'; btn.textContent = T('Show');
    btn.setAttribute('aria-label', T('Show password')); btn.setAttribute('aria-pressed', 'false');
    btn.addEventListener('click', function () {
      var show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      btn.textContent = show ? T('Hide') : T('Show');
      btn.setAttribute('aria-pressed', String(show));
      btn.setAttribute('aria-label', show ? T('Hide password') : T('Show password'));
    });
    wrap.appendChild(btn);
    if (inp.hasAttribute('data-pw-strength')) {
      var meter = document.createElement('div'); meter.className = 'pw-meter'; meter.innerHTML = '<span></span>';
      var hint = document.createElement('div'); hint.className = 'pw-hint'; hint.setAttribute('aria-live', 'polite');
      outer.appendChild(meter); outer.appendChild(hint);
      var LABELS = ['', T('Weak'), T('Fair'), T('Good'), T('Strong')], COLORS = ['#eef2f7', '#dc2626', '#f59e0b', '#2563eb', '#16a34a'];
      var upd = function () {
        var sc = AFPL.passwordScore(inp.value, inp.getAttribute('data-pw-avoid'));
        meter.firstChild.style.width = (sc * 25) + '%';
        meter.firstChild.style.background = COLORS[sc];
        hint.textContent = inp.value ? T('Strength: {label}', { label: LABELS[sc] }) + (sc < 3 ? ' · ' + T('use 10+ characters with numbers and capitals') : '') : T('Use at least 6 characters. Longer is safer.');
      };
      inp.addEventListener('input', upd); upd();
    }
  });
  // "Confirm password" must match: <input data-match="#otherId">
  document.querySelectorAll('input[data-match]').forEach(function (inp) {
    var other = document.querySelector(inp.getAttribute('data-match'));
    if (!other) return;
    var chk = function () { inp.setCustomValidity(inp.value && inp.value !== other.value ? T('Passwords do not match') : ''); };
    inp.addEventListener('input', chk); other.addEventListener('input', chk);
  });
};

/* ---------- Warn before leaving a form with unsaved changes (form[data-dirty-guard]) ---------- */
AFPL.initDirtyGuard = function () {
  var forms = document.querySelectorAll('form[data-dirty-guard]');
  if (!forms.length) return;
  var dirty = false;
  forms.forEach(function (f) {
    f.addEventListener('input', function () { dirty = true; });
    f.addEventListener('change', function () { dirty = true; });
    f.addEventListener('submit', function (e) { setTimeout(function () { if (!e.defaultPrevented) dirty = false; }, 0); });
  });
  window.addEventListener('beforeunload', function (e) {
    if (!dirty) return;
    e.preventDefault(); e.returnValue = '';
  });
  AFPL.markClean = function () { dirty = false; };
};

/* ---------- Back-to-top button on long pages ---------- */
AFPL.initToTop = function () {
  if (!document.body.classList.contains('has-shell')) return;
  var b = document.createElement('button');
  b.type = 'button'; b.className = 'to-top d-print-none'; b.setAttribute('aria-label', T('Back to top'));
  b.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12 7-7 7 7"/><path d="M12 19V5"/></svg>';
  b.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });
  document.body.appendChild(b);
  if (document.querySelector('.form-actions')) document.body.classList.add('has-form-actions');
  var onScroll = function () { b.classList.toggle('show', window.scrollY > 600); };
  window.addEventListener('scroll', onScroll, { passive: true }); onScroll();
};

document.addEventListener('DOMContentLoaded', function () {
  AFPL.initToasts();
  AFPL.initSidebar();
  AFPL.initSearch();
  AFPL.countUp();
  AFPL.initRowLinks();
  AFPL.initLiveFilters();
  AFPL.initDataToggles();
  AFPL.initDropZones();
  AFPL.initTableSearch();
  AFPL.initCounters();
  AFPL.initPasswords();
  AFPL.initDirtyGuard();
  AFPL.initToTop();
  document.querySelectorAll('select[data-picker]').forEach(AFPL.picker);    // search box on department lists etc.
  if (window.bootstrap) document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) { new bootstrap.Tooltip(el); });
});

/* ---------- Small helper: wait until the user stops typing ---------- */
AFPL.debounce = function (fn, ms) {
  var t;
  return function () { var a = arguments, self = this; clearTimeout(t); t = setTimeout(function () { fn.apply(self, a); }, ms); };
};

/* ---------- Fill a <datalist> with suggestions from the server ---------- */
AFPL.suggest = function (input, list, url, mapFn) {
  if (!input || !list) return;
  input.addEventListener('input', AFPL.debounce(function () {
    var q = input.value.trim();
    if (q.length < 2) return;
    fetch(url + (url.indexOf('?') >= 0 ? '&' : '?') + 'q=' + encodeURIComponent(q), { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : []; })
      .then(function (items) {
        list.innerHTML = '';
        items.forEach(function (it) {
          var o = document.createElement('option');
          var m = mapFn ? mapFn(it) : { value: it };
          o.value = m.value; if (m.label) o.label = m.label;
          list.appendChild(o);
        });
      }).catch(function () {});
  }, 250));
};

/* ---------- Shrink phone photos before upload (saves data and time) ---------- */
AFPL.compressPhoto = function (input, maxBytes) {
  input.addEventListener('change', function () {
    var file = input.files && input.files[0];
    if (!file || !file.type.match(/^image\//) || !window.DataTransfer) return;
    var img = new Image(), url = URL.createObjectURL(file);
    img.onload = function () {
      var max = 1600, w = img.width, h = img.height;
      if (w > max || h > max) { var s = max / Math.max(w, h); w = Math.round(w * s); h = Math.round(h * s); }
      var canvas = document.createElement('canvas'); canvas.width = w; canvas.height = h;
      canvas.getContext('2d').drawImage(img, 0, 0, w, h);
      URL.revokeObjectURL(url);
      var tryQuality = function (q) {
        canvas.toBlob(function (blob) {
          if (!blob) return;
          if (blob.size > maxBytes && q > 0.4) { tryQuality(q - 0.15); return; }
          var dt = new DataTransfer();
          dt.items.add(new File([blob], file.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' }));
          input.files = dt.files;
        }, 'image/jpeg', q);
      };
      tryQuality(0.75);
    };
    img.src = url;
  });
};

/* ---------- Show the chosen photo below its file box ---------- */
AFPL.photoPreview = function (input) {
  var box = document.getElementById(input.id + '_preview');
  if (!box) return;
  var url = null;
  function clear() {
    if (url) { URL.revokeObjectURL(url); url = null; }
    box.innerHTML = '';
    box.hidden = true;
  }
  input.addEventListener('change', function () {
    clear();
    var file = input.files && input.files[0];
    if (!file || !file.type.match(/^image\//)) return;
    url = URL.createObjectURL(file);
    var img = document.createElement('img');
    img.src = url;
    img.alt = file.name;
    var cap = document.createElement('div');
    cap.className = 'photo-preview-bar';
    var name = document.createElement('span');
    name.className = 'photo-preview-name';
    name.textContent = T('New photo') + ': ' + file.name;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-sm btn-outline-danger';
    btn.textContent = T('Remove photo');
    btn.addEventListener('click', function () { input.value = ''; clear(); input.focus(); });
    cap.appendChild(name);
    cap.appendChild(btn);
    box.appendChild(img);
    box.appendChild(cap);
    box.hidden = false;
  });
};

/* ---------- Photo drop boxes (.drop-zone around a file box) ----------
   The see-through file box covers the whole area, so a click opens the chooser and a
   dropped file lands in it by itself. Here: highlight while dragging, and refuse non-photos. */
AFPL.initDropZones = function () {
  document.querySelectorAll('.drop-zone').forEach(function (zone) {
    var depth = 0, input = zone.querySelector('input[type=file]');
    zone.addEventListener('dragenter', function () { depth++; zone.classList.add('drag'); });
    zone.addEventListener('dragleave', function () { if (--depth <= 0) { depth = 0; zone.classList.remove('drag'); } });
    zone.addEventListener('drop', function (e) {
      depth = 0; zone.classList.remove('drag');
      var f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f && !/^image\//.test(f.type)) {
        e.preventDefault();
        AFPL.toast(T('This file is not a valid photo (use JPG or PNG).'), 'warning');
        if (input) input.focus();
      }
    });
  });
};

/* ---------- Add / Edit Kaizen form behaviour ---------- */
/* ---------- Searchable picker (one search box with the list under it) over a plain <select> ----------
   Click / tap the box: the whole list opens under it (only the chosen department's names, with a
   "Show all departments" link). Type: the list narrows to the matching names. Arrow keys + Enter or a
   click choose. Only a name from the list can be chosen. The real <select> stays in the form (hidden) and
   gets the value, so the server, the department fill-in and the form check work as before; without
   JavaScript the plain select is shown. Used for every <select data-picker> (departments, parts / machines,
   pillars, themes, supervisors). A first choice like "All departments" stays in the list; "-- Select --" does not.
   A value set from code (select.value = ...) shows in the box at once. */
AFPL.pickerCount = 0;
AFPL.picker = function (select) {
  if (!select || select.dataset.pickerReady || select.disabled) return;
  select.dataset.pickerReady = '1';
  var blankOpt = Array.prototype.filter.call(select.options, function (o) { return o.value === ''; })[0];
  var blankText = blankOpt && !/^\s*--/.test(blankOpt.text) ? blankOpt.text.trim() : '';
  var readAll = function () {                        // read each time: code may add an option later
    return Array.prototype.filter.call(select.options, function (o) { return o.value !== '' || blankText; })
      .map(function (o) {
        return { value: o.value, text: o.text.trim(), cell: o.dataset.cell || '', code: o.dataset.code || '' };
      });
  };
  var all = readAll();
  var uid = (select.id || select.name || 'picker') + '_search' + (select.id ? '' : '_' + (++AFPL.pickerCount));

  var wrap = document.createElement('div');
  wrap.className = 'picker';
  select.parentNode.insertBefore(wrap, select);
  var input = document.createElement('input');
  input.type = 'text';
  input.id = uid;
  // same look and size as the other drop-downs (form-select gives the arrow on the right)
  input.className = select.className.replace(/\bform-select\b/, 'form-select picker-input');
  input.placeholder = blankText || T('Type to search…');
  input.autocomplete = 'off';
  input.spellcheck = false;
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-expanded', 'false');
  input.setAttribute('aria-controls', uid + '_list');
  var list = document.createElement('ul');
  list.className = 'picker-list';
  list.id = uid + '_list';
  list.setAttribute('role', 'listbox');
  list.hidden = true;
  var deptSel = select.dataset.dept ? document.querySelector(select.dataset.dept) : null;
  var hint = document.createElement('div');          // count / "Show all departments" - only for lists that follow a department
  hint.className = 'form-text picker-hint';
  hint.setAttribute('aria-live', 'polite');
  if (select.getAttribute('style')) wrap.setAttribute('style', select.getAttribute('style'));   // e.g. max-width
  wrap.appendChild(input);
  wrap.appendChild(list);
  wrap.appendChild(select);
  if (deptSel) wrap.parentNode.insertBefore(hint, wrap.nextSibling);
  select.hidden = true;
  select.tabIndex = -1;
  select.pickerInput = input;                        // the form check marks / focuses this box instead
  var label = document.querySelector('label[for="' + select.id + '"]');
  if (label) label.setAttribute('for', uid);
  var aria = select.dataset.pickerLabel || select.getAttribute('aria-label');
  if (aria) input.setAttribute('aria-label', aria);
  if (select.getAttribute('aria-describedby')) input.setAttribute('aria-describedby', select.getAttribute('aria-describedby'));
  if (select.classList.contains('is-invalid')) input.classList.add('is-invalid');

  var showAll = false, shown = [], active = -1;
  var chosen = function () {
    all = readAll();
    for (var i = 0; i < all.length; i++) if (all[i].value === select.value) return all[i];
    return null;
  };
  var showChosen = function () { var c = chosen(); input.value = c ? c.text : ''; };
  var mark = function (text, q) {
    var i = q ? text.toLowerCase().indexOf(q) : -1;
    if (i < 0) return AFPL.esc(text);
    return AFPL.esc(text.slice(0, i)) + '<mark>' + AFPL.esc(text.slice(i, i + q.length)) + '</mark>' +
      AFPL.esc(text.slice(i + q.length));
  };

  var render = function (filterByText) {
    all = readAll();
    var c = chosen();
    var q = filterByText ? input.value.trim().toLowerCase() : '';
    var dept = (!showAll && deptSel && deptSel.value) ? String(deptSel.value) : '';
    var hiddenByDept = 0;
    shown = all.filter(function (o) {
      if (q && o.text.toLowerCase().indexOf(q) < 0 && o.code.toLowerCase().indexOf(q) < 0) return false;
      if (dept && o.cell && o.cell !== dept && !(c && o.value === c.value)) { hiddenByDept++; return false; }
      return true;
    });
    active = -1;
    for (var i = 0; i < shown.length; i++) if (c && shown[i].value === c.value) active = i;
    if (q && shown.length) active = 0;
    list.innerHTML = shown.map(function (o, i) {
      var sel = c && o.value === c.value;
      return '<li role="option" id="' + uid + '_o' + i + '" data-i="' + i + '" class="picker-opt' +
        (sel ? ' is-chosen' : '') + '" aria-selected="' + (sel ? 'true' : 'false') + '">' + mark(o.text, q) + '</li>';
    }).join('') || '<li class="picker-empty">' + AFPL.esc(T('Nothing matches “{q}”.', { q: input.value.trim() })) + '</li>';
    if (hiddenByDept) {
      hint.innerHTML = AFPL.esc(T('{n} name(s) of this department shown.', { n: shown.length })) +
        ' <a href="#" class="js-show-all">' + AFPL.esc(T('Show all departments')) + '</a>';
    } else {
      hint.textContent = shown.length ? T('{n} name(s) in the list.', { n: shown.length }) : '';
    }
    paintActive();
  };
  var paintActive = function () {
    Array.prototype.forEach.call(list.querySelectorAll('.picker-opt'), function (li, i) {
      li.classList.toggle('is-active', i === active);
      if (i === active) li.scrollIntoView({ block: 'nearest' });
    });
    if (active >= 0) input.setAttribute('aria-activedescendant', uid + '_o' + active);
    else input.removeAttribute('aria-activedescendant');
  };
  var open = function (filterByText) {
    render(filterByText);
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  };
  var close = function () {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  };
  var choose = function (o) {
    var changed = select.value !== (o ? o.value : '');
    select.value = o ? o.value : '';
    showChosen();
    close();
    input.classList.remove('is-invalid');
    if (changed) AFPL.fire(select);
  };
  // leaving the box: an exact name counts, an emptied box clears the choice, anything else goes back
  var settle = function () {
    var txt = input.value.trim().toLowerCase();
    if (!txt) { if (select.value) choose(null); else close(); return; }
    var c = chosen();
    if (c && c.text.toLowerCase() === txt) { close(); return; }
    var exact = all.filter(function (o) { return o.text.toLowerCase() === txt; });
    if (exact.length === 1) choose(exact[0]); else { showChosen(); close(); }
  };

  // the box is only a stand-in: its own typing / change events must not reach the form (live filters, dashboard)
  input.addEventListener('change', function (e) { e.stopPropagation(); });
  input.addEventListener('focus', function () { input.select(); open(false); });
  input.addEventListener('click', function () { if (list.hidden) open(false); });
  input.addEventListener('input', function () { open(true); });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (list.hidden) { open(false); return; }
      if (!shown.length) return;
      active = e.key === 'ArrowDown' ? Math.min(shown.length - 1, active + 1) : Math.max(0, active - 1);
      paintActive();
    } else if (e.key === 'Enter') {
      e.preventDefault();                                   // never sends the form from this box
      if (!list.hidden && active >= 0 && shown[active]) choose(shown[active]);
      else if (!list.hidden && shown.length === 1) choose(shown[0]);
      else open(true);
    } else if (e.key === 'Escape') {
      if (!list.hidden) { e.preventDefault(); showChosen(); close(); }
    } else if (e.key === 'Tab') {
      var c = chosen(), typed = input.value.trim().toLowerCase();
      if (!list.hidden && typed && active >= 0 && shown[active] && (!c || c.text.toLowerCase() !== typed)) choose(shown[active]);
      else settle();
    }
  });
  list.addEventListener('mousedown', function (e) { e.preventDefault(); });     // keep the focus in the box
  list.addEventListener('click', function (e) {
    var li = e.target.closest('.picker-opt');
    if (li) choose(shown[+li.dataset.i]);
  });
  input.addEventListener('blur', function () { setTimeout(function () { if (document.activeElement !== input) settle(); }, 0); });
  hint.addEventListener('mousedown', function (e) { if (e.target.classList.contains('js-show-all')) e.preventDefault(); });
  hint.addEventListener('click', function (e) {
    if (!e.target.classList.contains('js-show-all')) return;
    e.preventDefault(); showAll = true; input.focus(); open(false);
  });
  document.addEventListener('click', function (e) { if (!wrap.contains(e.target) && !hint.contains(e.target) && !list.hidden) settle(); });
  if (deptSel) deptSel.addEventListener('change', function () { showAll = false; render(false); });
  select.addEventListener('change', function () { if (document.activeElement !== input) showChosen(); });
  // a value set from code (dashboard chart click, department filled in from the machine) shows at once
  var proto = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  Object.defineProperty(select, 'value', {
    configurable: true,
    get: function () { return proto.get.call(select); },
    set: function (v) { proto.set.call(select, v); if (document.activeElement !== input) showChosen(); }
  });
  showChosen();
  render(false);
};

AFPL.fire = function (el) { el.dispatchEvent(new Event('change', { bubbles: true })); };

AFPL.initKaizenForm = function (opts) {
  var form = document.getElementById('kaizenForm');
  if (!form) return;
  var required = opts.required || [];
  var byId = function (id) { return document.getElementById(id); };
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                'September', 'October', 'November', 'December'].map(function (m) { return T(m); });

  /* Month is shown automatically from the implementation date */
  var date = byId('impl_date'), monthShow = byId('monthShow');
  var showMonth = function () {
    var v = date.value;
    monthShow.value = v ? MONTHS[parseInt(v.substr(5, 2), 10) - 1] + ' ' + v.substr(0, 4) : '';
  };
  date.addEventListener('change', showMonth); showMonth();

  /* "Other" theme opens a text box */
  var theme = byId('theme_id'), otherBox = byId('themeOtherBox');
  var toggleOther = function () {
    var opt = theme.options[theme.selectedIndex];
    otherBox.style.display = opt && opt.dataset.other === '1' ? '' : 'none';
  };
  theme.addEventListener('change', toggleOther); toggleOther();

  /* MP date / forwarded only when MP worthy = Yes */
  var toggleMP = function () {
    var yes = byId('mpYes').checked;
    document.querySelectorAll('.mp-only').forEach(function (el) { el.style.display = yes ? '' : 'none'; });
  };
  document.querySelectorAll('input[name=mp_worthy]').forEach(function (r) { r.addEventListener('change', toggleMP); });
  toggleMP();

  /* Part / machine: one search box with the list under it */
  document.querySelectorAll('select[data-picker]').forEach(AFPL.picker);

  /* Picking a machine fills in the department and the equipment no. when they are empty */
  var machine = byId('machine_id'), cell = byId('cell_id'), eqNo = byId('equipment_no');
  if (machine) {
    machine.addEventListener('change', function () {
      var o = machine.options[machine.selectedIndex];
      if (!o) return;
      if (cell && !cell.value && o.dataset.cell) { cell.value = o.dataset.cell; AFPL.fire(cell); }
      if (eqNo && !eqNo.value.trim() && o.dataset.code) eqNo.value = o.dataset.code;
    });
  }

  /* Why-why: the next empty line appears as soon as the one above is used */
  var whyRows = Array.prototype.slice.call(document.querySelectorAll('.why-row'));
  var addWhy = byId('addWhy');
  var hiddenWhy = function () {
    return whyRows.filter(function (r) { return r.classList.contains('d-none'); });
  };
  var showNextWhy = function () {
    var rest = hiddenWhy();
    if (!rest.length) return null;
    rest[0].classList.remove('d-none');
    if (addWhy) addWhy.disabled = hiddenWhy().length === 0;
    return rest[0];
  };
  whyRows.forEach(function (row, i) {
    row.querySelector('input').addEventListener('input', function (e) {
      var next = whyRows[i + 1];
      if (e.target.value.trim() && next && next.classList.contains('d-none')) showNextWhy();
    });
  });
  if (addWhy) {
    addWhy.disabled = hiddenWhy().length === 0;
    addWhy.addEventListener('click', function () {
      var row = showNextWhy();
      if (row) row.querySelector('input').focus();
    });
  }

  /* Horizontal deployment plan: add / clear rows */
  var hdRows = Array.prototype.slice.call(document.querySelectorAll('.hd-row'));
  var addHd = byId('addHd');
  if (addHd) addHd.addEventListener('click', function () {
    for (var i = 0; i < hdRows.length; i++) {
      if (hdRows[i].classList.contains('d-none')) {
        hdRows[i].classList.remove('d-none');
        hdRows[i].querySelector('input').focus();
        addHd.disabled = !hdRows.filter(function (r) { return r.classList.contains('d-none'); }).length;
        return;
      }
    }
    AFPL.toast(T('No more rows can be added.'), 'info');
    addHd.disabled = true;
  });
  document.querySelectorAll('.js-hd-clear').forEach(function (b) {
    b.addEventListener('click', function () {
      var row = b.closest('tr');
      row.querySelectorAll('input').forEach(function (i) { i.value = ''; });
      row.querySelectorAll('select').forEach(function (s) { s.selectedIndex = 0; });
      if (addHd) addHd.disabled = false;
      updateFill();
    });
  });

  /* Cost: total adds itself up, but the user may still type over it */
  var mat = byId('material_cost'), lab = byId('labour_cost'), tot = byId('cost_incurred');
  var totTouched = false;
  if (tot) tot.addEventListener('input', function () { totTouched = true; });
  var sumCost = function () {
    if (totTouched) return;
    var a = parseFloat(mat.value || '0'), b = parseFloat(lab.value || '0');
    if (!mat.value && !lab.value) return;
    tot.value = Math.round(((isNaN(a) ? 0 : a) + (isNaN(b) ? 0 : b)) * 100) / 100;
  };
  if (mat && lab && tot) { mat.addEventListener('input', sumCost); lab.addEventListener('input', sumCost); }

  /* "How much of the sheet is filled" meter – encourages, never blocks */
  var bar = byId('fillBar'), pct = byId('fillPct');
  var counted = Array.prototype.filter.call(
    form.querySelectorAll('input, select, textarea'),
    function (el) {
      return el.name && el.type !== 'hidden' && el.type !== 'file' &&
             el.name !== 'csrf_token' && el.name !== 'remarks' && el.name !== 'action' &&
             el.name.indexOf('remove_') !== 0;
    });
  var groups = {};
  counted.forEach(function (el) { groups[el.name] = true; });
  var names = Object.keys(groups);
  function updateFill() {
    if (!bar) return;
    var done = 0;
    names.forEach(function (n) {
      var els = form.elements[n];
      els = (els && els.length !== undefined && !els.tagName) ? Array.prototype.slice.call(els) : [els];
      var filled = els.some(function (el) {
        if (!el) return false;
        if (el.type === 'checkbox' || el.type === 'radio') return el.checked && el.value !== 'No';
        return String(el.value || '').trim() !== '';
      });
      if (filled) done++;
    });
    var p = names.length ? Math.round(done * 100 / names.length) : 0;
    bar.style.width = p + '%';
    bar.className = p >= 70 ? 'ok' : (p >= 40 ? 'mid' : '');
    pct.textContent = p + '%';
  }
  form.addEventListener('input', updateFill);
  form.addEventListener('change', updateFill);
  updateFill();

  /* Suggestions (copy-from box) */
  AFPL.suggest(byId('copySearch'), byId('copyList'), opts.searchUrl,
    function (k) { return { value: k.kaizen_no, label: k.part_machine + ' – ' + (k.cell || '') }; });

  /* Photos */
  document.querySelectorAll('.js-photo').forEach(function (inp) {
    AFPL.photoPreview(inp);
    AFPL.compressPhoto(inp, opts.maxPhotoBytes);
  });

  /* Checks before sending. Only the few required boxes block; the rest is free.
     The server checks the same things again. */
  form.addEventListener('submit', function (e) {
    var btn = e.submitter;
    if (btn && btn.value === 'draft') return;                       // drafts may be incomplete
    var problems = [], firstBad = null;
    required.forEach(function (n) {
      var el = form.elements[n];
      if (!el || el.length !== undefined && !el.tagName) return;
      if (String(el.value || '').trim()) return;
      if (el.pickerInput) el = el.pickerInput;                    // searchable list: mark the search box
      var lab = form.querySelector('label[for="' + el.id + '"]');
      problems.push(T('{field} is required.', { field: lab ? lab.textContent.replace('*', '').trim() : n }));
      el.classList.add('is-invalid');
      if (!firstBad) firstBad = el;
    });
    var app = parseInt(form.hd_applicable.value || '0', 10), imp = parseInt(form.hd_implemented.value || '0', 10);
    if (imp > app) problems.push(T('HD implemented cannot be more than HD applicability.'));
    if (byId('mpYes').checked && !form.mp_date.value) problems.push(T('MP Date is required when MP Worthy is Yes.'));
    if (date.value && date.value > date.max) problems.push(T('Implementation date cannot be a future date.'));
    var ks = byId('kaizen_start'), kf = byId('kaizen_finish');
    if (ks && kf && ks.value && kf.value && kf.value < ks.value) {
      problems.push(T('Finished date cannot be before the kaizen start date.'));
    }
    if (problems.length) {
      e.preventDefault();
      AFPL.toast('<b>' + AFPL.esc(T('Please correct before submitting:')) + '</b><ul class="mb-0 mt-1 ps-3">' +
        problems.map(function (p) { return '<li>' + AFPL.esc(p) + '</li>'; }).join('') + '</ul>', 'danger', { html: true });
      var first = firstBad || form.querySelector('.is-invalid');
      if (first) { first.scrollIntoView({ behavior: 'smooth', block: 'center' }); first.focus({ preventScroll: true }); }
      return;
    }
    // Stop double-submits on slow networks
    setTimeout(function () { form.querySelectorAll('.form-actions button').forEach(function (b) { b.disabled = true; }); }, 0);
  });
  form.addEventListener('input', function (e) { e.target.classList.remove('is-invalid'); });
};
