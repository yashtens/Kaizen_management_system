/* AFPL Kaizen Portal - live dashboard (Chart.js, bundled locally).

   How "real time" works:
   - Every 5 seconds the page asks /dashboard/version for a tiny fingerprint of the data.
   - When the fingerprint changes (kaizen submitted / approved / edited / deleted, target or
     master list changed) all visuals are reloaded from /dashboard/data straight away.
   - Polling pauses while the browser tab is hidden and resumes when it is shown again.
   - These background calls do not count as "activity" for the 30-minute auto logout.

   Power BI style interaction:
   - Slicers (filter boxes) apply instantly, no page reload.
   - Clicking a bar / slice / row filters the WHOLE dashboard (cross-filter); click again to remove.
   - Active filters show as chips; "Open these kaizens in Register" drills through to the rows.

   Colour rules:
   - Categories get colours in a FIXED order (validated colour-blind-safe palette); a department
     or pillar keeps the same colour on every refresh and in every chart. 9th+ series = grey "Other".
   - Status colours (amber/green/red) are only used for kaizen status.
   - Heatmap uses one hue, light -> dark. One y-axis per chart. Every chart has a "View data" table. */
var AFPL = window.AFPL || {};

(function () {
  'use strict';
  var PALETTE = ['#2563eb', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];
  var OTHER = '#9e9e9e';
  var STATUS = { Submitted: '#fbb315', Approved: '#0aac23', Returned: '#dc3c3d' };
  var INK = '#0f172a', INK2 = '#64748b', GRID = '#edf1f5', AXIS = '#cbd5e1', SURFACE = '#ffffff';   // match the page ink (app.css tokens)
  // Good / needs attention / behind: only for "are we on target", always shown with a word as well.
  var TONE = { good: '#16a34a', warn: '#f59e0b', bad: '#dc2626', info: '#2563eb' };
  var TONE_TEXT = { good: '#15803d', warn: '#b45309', bad: '#b91c1c', info: '#1d4ed8' };
  // Small line icons for the "What the numbers say" list (Lucide, same set as the rest of the portal)
  var ICO = {
    trend: '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
    down: '<polyline points="22 17 13.5 8.5 8.5 13.5 2 7"/><polyline points="16 17 22 17 22 11"/>',
    target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    factory: '<path d="M2 20a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8l-7 5V8l-7 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/>',
    layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    tag: '<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/>',
    rupee: '<path d="M6 3h12"/><path d="M6 8h12"/><path d="m6 13 8.5 8"/><path d="M6 13h3"/><path d="M9 13c6.667 0 6.667-10 0-10"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>'
  };
  function svg(name, size) {
    return '<svg width="' + (size || 16) + '" height="' + (size || 16) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
           'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + ICO[name] + '</svg>';
  }
  var SEQ = ['#eaf2fc', '#c6dcf7', '#94bdef', '#5f9ae5', '#2f76d2', '#1b55a0'];   // heatmap: one hue, light -> dark

  var POLL_MS = 5000, FULL_REFRESH_MS = 5 * 60 * 1000, TV_PAGE_MS = 30000;
  var PAGES = ['overview', 'departments', 'categories', 'savings', 'people'];
  var CHART_PAGE = {
    target: 'overview', cumulative: 'overview', dept_total: 'overview', pillar_share: 'overview',
    dept_pillar: 'overview', cost_share: 'overview', pillar_trend: 'overview',
    by_dept: 'departments', hd_dept: 'departments',
    by_pillar: 'categories', pqcdsm: 'categories', themes: 'categories', mp_funnel: 'categories',
    cost: 'savings', cost_dept: 'savings', improvement: 'savings',
    people: 'people', status: 'people', ageing: 'people', turnaround: 'people',
    gauge: 'overview', dept_bubble: 'departments'
  };
  var UNIT = { cost: 'inr', cost_dept: 'inr', cost_share: 'inr', improvement: 'pct', turnaround: 'days' };
  var NO_TOTAL = { improvement: 1, turnaround: 1, pqcdsm: 1, mp_funnel: 1, cumulative: 1, gauge: 1, dept_bubble: 1 };
  var T = AFPL.t;
  var FILTER_LABEL = { cell: T('Department'), pillar: T('Pillar'), theme: T('Theme'),
                      letter: T('P/Q/C/D/S/M'), who: T('Implementer') };
  // Charts that share colours, so the same thing has the same colour everywhere
  var COLOUR_GROUP = { target: 'hd', hd_dept: 'hd', cost: 'cost', cost_dept: 'cost', pillar_share: 'by_pillar',
                       dept_pillar: 'by_pillar', pillar_trend: 'by_pillar', dept_tree: 'by_pillar' };

  var opts, form, data = null, charts = {}, dirty = {}, seq = 0, busy = false, lastFull = 0;
  var tvTimer = null, currentPage = 'overview', sortKey = 'kaizens', sortDir = -1;
  // Keys are the series names as the server sends them, so they follow the chosen language.
  var colourMaps = { hd: {}, cost: {} };
  colourMaps.hd[T('Kaizens')] = PALETTE[0];
  colourMaps.hd[T('HD implemented')] = PALETTE[1];
  colourMaps.hd[T('HD applicable')] = PALETTE[2];
  colourMaps.cost[T('Cost incurred (₹)')] = PALETTE[0];
  colourMaps.cost[T('Cost saved / year (₹)')] = PALETTE[1];

  // "Nirmala UI" (Windows) / "Noto Sans Devanagari" (Android) draw Hindi correctly in charts.
  Chart.defaults.font.family = '"Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, "Nirmala UI", "Noto Sans Devanagari", sans-serif';
  Chart.defaults.color = INK2;
  Chart.defaults.plugins.legend.labels.boxWidth = 12;
  Chart.defaults.plugins.legend.labels.boxHeight = 12;
  Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(15,23,42,0.94)';
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.plugins.tooltip.cornerRadius = 8;
  Chart.defaults.plugins.tooltip.titleFont = { weight: '600' };
  Chart.defaults.plugins.tooltip.boxPadding = 4;
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
  Chart.defaults.plugins.legend.labels.pointStyle = 'rectRounded';
  Chart.defaults.maintainAspectRatio = false;

  /* ---------------------------------------------------------------- small helpers */
  function $(id) { return document.getElementById(id); }
  function setText(id, t) { var el = $(id); if (el) el.textContent = t; }
  function esc(s) { return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(n) { return (n === null || n === undefined) ? '–' : Number(n).toLocaleString('en-IN', { maximumFractionDigits: 0 }); }
  function inr(n) { return '₹ ' + fmt(n); }
  function money(n) {        // ₹ 3.93 Cr / ₹ 21.4 L / ₹ 45,000
    n = n || 0;
    var a = Math.abs(n), s = n < 0 ? '-' : '';
    return a >= 1e7 ? '₹ ' + s + (a / 1e7).toFixed(2) + ' Cr' : a >= 1e5 ? '₹ ' + s + (a / 1e5).toFixed(1) + ' L' : inr(n);
  }
  function fmtUnit(v, unit, short) {
    if (v === null || v === undefined) return '–';
    if (unit === 'inr') return short ? money(v) : inr(v);
    if (unit === 'pct') return (v > 0 ? '+' : '') + Number(v).toLocaleString('en-IN', { maximumFractionDigits: 1 }) + '%';
    if (unit === 'days') return Number(v).toLocaleString('en-IN', { maximumFractionDigits: 1 }) + ' d';
    return fmt(v);
  }
  function pct(a, b) { return b ? Math.round(a * 100 / b) : null; }
  function sum(arr) { return arr.reduce(function (a, b) { return a + (b || 0); }, 0); }
  function hexA(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }
  function darkText(hex) {        // true when dark text reads better than white on this colour
    var n = parseInt(hex.slice(1), 16), r = (n >> 16) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    function lin(c) { return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
    var L = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
    return (L + 0.05) / 0.05 > 1.05 / (L + 0.05);
  }
  function totalFooter(axis) {
    return function (items) { return T('Total: {value}', { value: fmt(sum(items.map(function (it) { return it.parsed[axis]; }))) }); };
  }
  function niceDate(s) { if (!s) return ''; var p = String(s).slice(0, 10).split('-'); return p.length === 3 ? p[2] + '-' + p[1] + '-' + p[0] : s; }

  /* Same entity -> same colour, assigned in order of first appearance (never cycled). */
  function colourFor(chartId, name) {
    var group = COLOUR_GROUP[chartId] || chartId;
    var map = colourMaps[group] || (colourMaps[group] = {});
    if (name === 'Other' || name === T('Other')) return OTHER;
    if (!(name in map)) {
      var used = Object.keys(map).length;
      map[name] = used < PALETTE.length ? PALETTE[used] : OTHER;
    }
    return map[name];
  }

  /* ---------------------------------------------------------------- chart building blocks */
  function axes(o) {
    o = o || {};
    var tick = o.unit ? function (v) { return fmtUnit(v, o.unit, true); } : undefined;
    var value = {
      beginAtZero: true, stacked: !!o.stacked,
      grid: { color: GRID, drawTicks: false }, border: { display: false },
      ticks: { precision: 0, padding: 6, callback: tick }
    };
    var cat = { stacked: !!o.stacked, grid: { display: false }, border: { color: AXIS }, ticks: { autoSkip: false } };
    if (o.horizontal) {
      cat.ticks = { autoSkip: false, callback: function (v) { var l = String(this.getLabelForValue(v)); return l.length > 24 ? l.slice(0, 23) + '…' : l; } };
      return { x: value, y: cat };
    }
    return { x: cat, y: value };
  }

  function barDataset(chartId, s, stacked, horizontal) {
    var c = colourFor(chartId, s.name);
    return {
      label: s.name, data: s.data, backgroundColor: c, hoverBackgroundColor: c,
      borderColor: SURFACE, borderWidth: stacked ? (horizontal ? { right: 2 } : { top: 2 }) : 0,
      borderRadius: stacked ? 0 : 4, borderSkipped: 'start',
      maxBarThickness: 36, categoryPercentage: 0.75, barPercentage: 0.9
    };
  }

  function lineDataset(chartId, s, dashed) {
    var c = dashed ? INK : colourFor(chartId, s.name);
    return {
      type: 'line', label: s.name, data: s.data, borderColor: c, backgroundColor: c, borderWidth: 2,
      borderDash: dashed ? [6, 4] : [], pointRadius: 4, pointHoverRadius: 6, pointBorderColor: SURFACE,
      pointBorderWidth: 2, tension: 0, spanGaps: true
    };
  }

  function tooltipUnit(unit) {
    return { callbacks: { label: function (c) {
      var v = c.parsed.x !== undefined && c.chart.options.indexAxis === 'y' ? c.parsed.x : c.parsed.y;
      return c.dataset.label + ': ' + fmtUnit(v, unit);
    } } };
  }

  /* Value written at the end of each horizontal bar (ranked lists only). */
  function endLabels(unit) {
    return {
    id: 'endLabels',
    afterDatasetsDraw: function (chart) {
      var ctx = chart.ctx;
      ctx.save(); ctx.font = '600 11px system-ui, sans-serif'; ctx.fillStyle = INK; ctx.textBaseline = 'middle';
      chart.data.datasets.forEach(function (ds, di) {
        var meta = chart.getDatasetMeta(di);
        if (meta.hidden) return;
        meta.data.forEach(function (bar, i) {
          var v = ds.data[i];
          if (v === null || v === undefined) return;
          var neg = v < 0;
          ctx.textAlign = neg ? 'right' : 'left';
          ctx.fillText(fmtUnit(v, unit, true), bar.x + (neg ? -4 : 4), bar.y);
        });
      });
      ctx.restore();
    }
    };
  }

  /* "% achieved" written above each month (only where a target exists). */
  /* "% of target" above each month that has started: a small pill, green / amber / red with the number. */
  var PILL = { good: ['#f0fdf4', '#15803d'], warn: ['#fffbeb', '#b45309'], bad: ['#fef2f2', '#b91c1c'] };
  function pctLabels(first) {
    return {
    id: 'pctLabels',
    afterDatasetsDraw: function (chart) {
      var d = chart.$d || first;
      if (!d || !d.pct) return;
      var ctx = chart.ctx, top = chart.getDatasetMeta(1), y = chart.scales.y;
      ctx.save(); ctx.font = '600 11px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      top.data.forEach(function (bar, i) {
        var p = d.pct[i];
        if (p === null || p === undefined || (d.started && !d.started[i])) return;   // future month: nothing to say yet
        var stackTop = y.getPixelForValue((d.series[0].data[i] || 0) + (d.series[1].data[i] || 0));
        var tgt = d.target[i] ? y.getPixelForValue(d.target[i]) : stackTop;
        var text = p + '%', w = ctx.measureText(text).width + 12, h = 18, cy = Math.max(Math.min(stackTop, tgt) - 14, chart.chartArea.top - 10);
        var tone = PILL[verdict(p)] || PILL.bad;
        ctx.fillStyle = tone[0]; ctx.strokeStyle = tone[1]; ctx.lineWidth = 1;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(bar.x - w / 2, cy - h / 2, w, h, 9); else ctx.rect(bar.x - w / 2, cy - h / 2, w, h);
        ctx.fill(); ctx.globalAlpha = 0.35; ctx.stroke(); ctx.globalAlpha = 1;
        ctx.fillStyle = tone[1];
        ctx.fillText(text, bar.x, cy + 0.5);
      });
      ctx.restore();
    }
    };
  }

  /* Months that have not started yet: a light band, so the empty space is clearly "still to come". */
  function futureBand(first) {
    return {
      id: 'futureBand',
      beforeDatasetsDraw: function (chart) {
        var d = chart.$d || first, x = chart.scales.x, area = chart.chartArea;
        if (!d || !d.started) return;
        var i = d.started.indexOf(false);
        if (i < 0) return;
        var step = d.labels.length > 1 ? x.getPixelForValue(1) - x.getPixelForValue(0) : area.right - area.left;
        var left = Math.max(area.left, x.getPixelForValue(i) - step / 2), ctx = chart.ctx;
        ctx.save();
        ctx.fillStyle = 'rgba(241, 245, 249, 0.75)';
        ctx.fillRect(left, area.top, area.right - left, area.bottom - area.top);
        ctx.strokeStyle = AXIS; ctx.setLineDash([4, 4]); ctx.beginPath();
        ctx.moveTo(left, area.top); ctx.lineTo(left, area.bottom); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = INK2; ctx.font = '600 11px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
        ctx.fillText(T('Coming months'), left + 8, area.top + 6);
        ctx.restore();
      }
    };
  }

  function stackedBar(id, d) {
    return {
      type: 'bar',
      data: { labels: d.labels, datasets: d.series.map(function (s) { return barDataset(id, s, true); }) },
      options: {
        interaction: { mode: 'nearest', axis: 'x', intersect: true }, scales: axes({ stacked: true }),
        plugins: { tooltip: { mode: 'index', intersect: false, filter: function (item) { return item.parsed.y > 0; },
          callbacks: { footer: function (items) { return T('Total: {value}', { value: fmt(sum(items.map(function (it) { return it.parsed.y; }))) }); } } } }
      }
    };
  }

  function hBar(id, d, unit) {
    return {
      type: 'bar',
      data: { labels: d.labels, datasets: d.series.map(function (s) { return barDataset(id, s, false, true); }) },
      options: {
        indexAxis: 'y', scales: axes({ horizontal: true, unit: unit }), layout: { padding: { right: 56 } },
        plugins: { legend: { display: false }, tooltip: tooltipUnit(unit) }
      },
      plugins: [endLabels(unit)]
    };
  }

  function doughnut(d, colours, o) {
    o = o || {};
    var unit = o.unit;
    var cfg = {
      type: o.pie ? 'pie' : 'doughnut',
      data: { labels: d.labels, datasets: [{ data: d.series[0].data, backgroundColor: colours,
        borderColor: SURFACE, borderWidth: 2, hoverOffset: 6 }] },
      options: { cutout: o.pie ? 0 : '58%', plugins: { legend: { position: o.labels ? 'bottom' : 'right' },
        tooltip: { callbacks: { label: function (c) {
          var total = sum(c.dataset.data) || 1;
          return c.label + ': ' + fmtUnit(c.parsed, unit) + ' (' + Math.round(c.parsed * 100 / total) + '%)';
        } } } } }
    };
    if (o.labels) {
      cfg.options.layout = { padding: { top: 20, bottom: 24, left: 72, right: 72 } };
      cfg.plugins = [sliceLabels(unit)];
    }
    return cfg;
  }

  /* "value (x%)" outside each slice with a short leader line; tiny slices (< 4%) are left to the tooltip. */
  function sliceLabels(unit) {
    return {
      id: 'sliceLabels',
      afterDatasetsDraw: function (chart) {
        var ds = chart.data.datasets[0], meta = chart.getDatasetMeta(0), total = 0;
        meta.data.forEach(function (a, i) { if (chart.getDataVisibility(i)) total += ds.data[i] || 0; });
        if (!total) return;
        var ctx = chart.ctx;
        ctx.save(); ctx.font = '600 11px system-ui, sans-serif'; ctx.fillStyle = INK; ctx.strokeStyle = INK2;
        ctx.lineWidth = 1; ctx.textBaseline = 'middle';
        meta.data.forEach(function (arc, i) {
          var v = ds.data[i];
          if (!chart.getDataVisibility(i) || !v || v / total < 0.04) return;
          var p = arc.getProps(['x', 'y', 'startAngle', 'endAngle', 'outerRadius'], true);
          var mid = (p.startAngle + p.endAngle) / 2, cos = Math.cos(mid), sin = Math.sin(mid);
          var x1 = p.x + cos * (p.outerRadius + 3), y1 = p.y + sin * (p.outerRadius + 3);
          var x2 = p.x + cos * (p.outerRadius + 13), y2 = p.y + sin * (p.outerRadius + 13);
          var x3 = x2 + (cos >= 0 ? 8 : -8);
          ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.lineTo(x3, y2); ctx.stroke();
          ctx.textAlign = cos >= 0 ? 'left' : 'right';
          ctx.fillText(fmtUnit(v, unit, true) + ' (' + Math.round(v * 100 / total) + '%)', x3 + (cos >= 0 ? 3 : -3), y2);
        });
        ctx.restore();
      }
    };
  }

  function verdict(p) { return p === null || p === undefined ? 'info' : p >= 100 ? 'good' : p >= 80 ? 'warn' : 'bad'; }
  function verdictText(p) {
    return { good: T('On track'), warn: T('Slightly behind'), bad: T('Behind target'), info: T('No target') }[verdict(p)];
  }

  /* Big "%" and the verdict word inside the half circle. */
  function gaugeText() {
    return {
      id: 'gaugeText',
      afterDatasetsDraw: function (chart) {
        var d = chart.$d, arc = chart.getDatasetMeta(0).data[0];
        if (!d || !arc) return;
        var ctx = chart.ctx, x = arc.x, y = arc.y, R = arc.outerRadius, w = R - arc.innerRadius;
        ctx.save(); ctx.textAlign = 'center';
        ctx.fillStyle = INK; ctx.font = '700 ' + Math.max(22, Math.round(R * 0.3)) + 'px system-ui, sans-serif';
        ctx.fillText(d.pct + '%', x, y - R * 0.22);
        ctx.fillStyle = TONE_TEXT[verdict(d.pct)]; ctx.font = '600 14px system-ui, sans-serif';
        ctx.fillText(verdictText(d.pct), x, y - 4);
        ctx.fillStyle = INK2; ctx.font = '12px system-ui, sans-serif';
        ctx.fillText('0%', x - R + w / 2, y + 16); ctx.fillText('100%', x + R - w / 2, y + 16);
        ctx.restore();
      }
    };
  }

  /* Department names next to the biggest bubbles (the rest: hover or "View data"). */
  function bubbleLabels() {
    return {
      id: 'bubbleLabels',
      afterDatasetsDraw: function (chart) {
        var d = chart.$d, meta = chart.getDatasetMeta(0);
        if (!d) return;
        // Departments on exactly the same spot share one label ("GDC, Core Shop"); biggest first
        var spots = {}, list = [];
        d.labels.forEach(function (l, i) {
          var key = d.series[0].data[i] + '|' + d.series[1].data[i];
          if (!spots[key]) { spots[key] = { i: i, names: [], n: d.series[0].data[i] || 0 }; list.push(spots[key]); }
          spots[key].names.push(l);
        });
        list.sort(function (a, b) { return b.n - a.n; });
        var ctx = chart.ctx, drawn = [], shown = 0;
        ctx.save(); ctx.font = '600 11px system-ui, sans-serif'; ctx.fillStyle = INK; ctx.textBaseline = 'middle';
        list.forEach(function (sp) {
          var pt = meta.data[sp.i];
          if (!pt || shown >= 6) return;
          var text = sp.names.length > 3 ? sp.names.slice(0, 2).join(', ') + ' +' + (sp.names.length - 2) : sp.names.join(', ');
          var w = ctx.measureText(text).width, r = pt.options.radius + 4;
          var right = pt.x + r + w < chart.chartArea.right;
          var box = { x1: right ? pt.x + r : pt.x - r - w, x2: right ? pt.x + r + w : pt.x - r, y1: pt.y - 8, y2: pt.y + 8 };
          if (drawn.some(function (o) { return box.x1 < o.x2 && box.x2 > o.x1 && box.y1 < o.y2 && box.y2 > o.y1; })) return;
          drawn.push(box); shown++;
          ctx.textAlign = right ? 'left' : 'right';
          ctx.fillText(text, right ? box.x1 : box.x2, pt.y);
        });
        ctx.restore();
      }
    };
  }

  var BUILDERS = {
    // Bullet style: a pale, wide bar = the month's target; the coloured bar inside = kaizens + HD done.
    target: function (d) {
      var hasTarget = d.target.some(function (v) { return v; });
      var sets = d.series.map(function (s, i) {
        var ds = barDataset('target', s, true);
        ds.stack = 'done'; ds.grouped = false; ds.order = 1;
        ds.maxBarThickness = hasTarget ? 22 : 36; ds.barPercentage = hasTarget ? 0.5 : 0.9;
        if (i === d.series.length - 1) ds.borderRadius = { topLeft: 4, topRight: 4 };
        return ds;
      });
      if (hasTarget) {
        sets.push({ label: T('Target'), data: d.target, stack: 'target', grouped: false, order: 2,
                    backgroundColor: 'rgba(148, 163, 184, 0.18)', hoverBackgroundColor: 'rgba(148, 163, 184, 0.28)',
                    borderColor: '#64748b', borderWidth: { top: 2, left: 0, right: 0, bottom: 0 }, borderSkipped: false,
                    borderRadius: 0, maxBarThickness: 44, barPercentage: 0.9, categoryPercentage: 0.8 });
      }
      return {
        type: 'bar', data: { labels: d.labels, datasets: sets },
        options: {
          interaction: { mode: 'index', intersect: false }, scales: axes({ stacked: true }),
          layout: { padding: { top: 30 } },
          plugins: { tooltip: { callbacks: { footer: function (items) {
            var dd = items[0].chart.$d, p = dd.pct[items[0].dataIndex];
            return p === null ? T('No target set') : T('Achieved: {value}%', { value: p });
          } } } }
        },
        plugins: [futureBand(d), pctLabels(d)]
      };
    },
    cumulative: function (d) {
      var area = lineDataset('cumulative', d.series[0], false);      // area: the light fill shows "how much so far"
      area.fill = 'origin'; area.backgroundColor = hexA(area.borderColor, 0.12); area.pointBackgroundColor = area.borderColor;
      return {
        type: 'line',
        data: { labels: d.labels, datasets: [area].concat(
          d.series[1].data.some(function (v) { return v; }) ? [lineDataset('cumulative', d.series[1], true)] : []) },
        options: { interaction: { mode: 'index', intersect: false }, scales: axes() }
      };
    },
    by_dept: function (d) { return stackedBar('by_dept', d); },
    by_pillar: function (d) { return stackedBar('by_pillar', d); },
    dept_total: function (d) { return hBar('dept_total', d); },
    themes: function (d) { return hBar('themes', d); },
    people: function (d) { return hBar('people', d); },
    cost_dept: function (d) { return hBar('cost_dept', d, 'inr'); },
    improvement: function (d) { return hBar('improvement', d, 'pct'); },
    mp_funnel: function (d) { return hBar('mp_funnel', d); },
    ageing: function (d) { return hBar('ageing', d); },
    hd_dept: function (d) {
      return {
        type: 'bar',
        data: { labels: d.labels, datasets: d.series.map(function (s) { return barDataset('hd_dept', s, false); }) },
        options: { interaction: { mode: 'index', intersect: false }, scales: axes() }
      };
    },
    pillar_share: function (d) {
      return doughnut(d, d.labels.map(function (l) { return colourFor('pillar_share', l); }), { pie: true, labels: true });
    },
    cost_share: function (d) {
      return doughnut(d, d.labels.map(function (l) { return colourFor('cost_share', l); }), { unit: 'inr', labels: true });
    },
    dept_pillar: function (d) {
      var shown = d.series.filter(function (s) { return s.data.some(function (v) { return v; }); });
      return {
        type: 'bar',
        data: { labels: d.labels, datasets: shown.map(function (s) { return barDataset('dept_pillar', s, true, true); }) },
        options: {
          indexAxis: 'y', interaction: { mode: 'index', axis: 'y', intersect: false },
          scales: axes({ stacked: true, horizontal: true }),
          plugins: { legend: { position: 'top' },
            tooltip: { filter: function (it) { return it.parsed.x > 0; }, callbacks: { footer: totalFooter('x') } } }
        }
      };
    },
    pillar_trend: function (d) {
      return {
        type: 'line',
        data: { labels: d.labels, datasets: d.series.map(function (s, i) {
          var c = colourFor('pillar_trend', s.name);
          return { label: s.name, data: s.data, borderColor: c, backgroundColor: hexA(c, 0.55), fill: i === 0 ? 'origin' : '-1',
                   borderWidth: 2, tension: 0.3, pointRadius: 0, pointHoverRadius: 5, pointBackgroundColor: c,
                   pointBorderColor: SURFACE, pointBorderWidth: 2 };
        }) },
        options: {
          interaction: { mode: 'index', intersect: false }, scales: axes({ stacked: true }),
          plugins: { legend: { position: 'top' },
            tooltip: { itemSort: function (a, b) { return b.datasetIndex - a.datasetIndex; },
                       filter: function (it) { return it.parsed.y > 0; }, callbacks: { footer: totalFooter('y') } } }
        }
      };
    },
    // Spider chart: one kaizen can count in several letters, so a pie (parts of one whole) would mislead.
    pqcdsm: function (d) {
      var c = PALETTE[0];
      return {
        type: 'radar',
        data: { labels: d.labels, datasets: [{ label: d.series[0].name, data: d.series[0].data, borderColor: c,
          backgroundColor: hexA(c, 0.16), borderWidth: 2, pointBackgroundColor: c, pointBorderColor: SURFACE,
          pointBorderWidth: 2, pointRadius: 4, pointHoverRadius: 7, pointHitRadius: 14 }] },
        options: { scales: { r: { beginAtZero: true, grid: { color: GRID }, angleLines: { color: GRID },
                                  pointLabels: { color: INK, font: { size: 12, weight: '600' } },
                                  ticks: { precision: 0, color: INK2, backdropColor: 'rgba(255,255,255,0.85)', maxTicksLimit: 5 } } },
                   plugins: { legend: { display: false } } }
      };
    },
    gauge: function (d) {
      var p = d.pct || 0, shown = Math.min(p, 100);
      return {
        type: 'doughnut',
        data: { labels: [T('Done'), T('Still to do')], datasets: [{ data: [shown, 100 - shown],
          backgroundColor: [TONE[verdict(p)], '#e2e8f0'], borderWidth: 0, hoverOffset: 0 }] },
        options: { rotation: -90, circumference: 180, cutout: '74%', events: [],
                   layout: { padding: { top: 8, bottom: 8 } }, plugins: { legend: { display: false }, tooltip: { enabled: false } } },
        plugins: [gaugeText()]
      };
    },
    dept_bubble: function (d) {
      var ppl = d.series[2].data, maxP = Math.max.apply(null, ppl.concat([1])), c = PALETTE[0],
          noMoney = !d.series[1].data.some(function (v) { return v > 0; });
      return {
        type: 'bubble',
        data: { labels: d.labels, datasets: [{ label: T('Departments'), data: d.labels.map(function (l, i) {
            return { x: d.series[0].data[i] || 0, y: d.series[1].data[i] || 0, r: 6 + 16 * Math.sqrt((ppl[i] || 0) / maxP) };
          }), backgroundColor: hexA(c, 0.3), hoverBackgroundColor: hexA(c, 0.5), borderColor: c, borderWidth: 1.5 }] },
        options: {
          layout: { padding: { top: 18, right: 28 } },
          scales: {
            x: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, ticks: { precision: 0 },
                 title: { display: true, text: T('Kaizens'), color: INK2 } },
            y: { beginAtZero: true, grid: { color: GRID }, border: { display: false }, suggestedMax: noMoney ? 100000 : undefined,
                 ticks: { maxTicksLimit: 6, callback: function (v) { return fmtUnit(v, 'inr', true); } },
                 title: { display: true, text: T('Cost saved / year (₹)'), color: INK2 } }
          },
          interaction: { mode: 'point', intersect: true },        // bubbles on the same spot: show them all
          plugins: { legend: { display: false }, tooltip: { callbacks: {
            title: function (items) { return items.map(function (it) { return it.chart.$d.labels[it.dataIndex]; }).join(', '); },
            label: function (it) {
              var dd = it.chart.$d, i = it.dataIndex;
              return [T('Kaizens') + ': ' + fmt(dd.series[0].data[i]), T('Cost saved / year (₹)') + ': ' + inr(dd.series[1].data[i]),
                      T('Implementers') + ': ' + fmt(dd.series[2].data[i])];
            } } } }
        },
        plugins: [bubbleLabels()]
      };
    },
    status: function (d) { return doughnut(d, d.labels.map(function (l) { return STATUS[l]; })); },
    cost: function (d) {
      return {
        type: 'line',
        data: { labels: d.labels, datasets: d.series.map(function (s, i) {
          var ds = lineDataset('cost', s, false);
          if (i === 1) { ds.fill = 'origin'; ds.backgroundColor = hexA(ds.borderColor, 0.1); ds.pointBackgroundColor = ds.borderColor; }
          return ds;
        }) },
        options: { interaction: { mode: 'index', intersect: false }, scales: axes({ unit: 'inr' }),
                   plugins: { tooltip: tooltipUnit('inr') } }
      };
    },
    turnaround: function (d) {
      return {
        type: 'line',
        data: { labels: d.labels, datasets: [lineDataset('turnaround', d.series[0], false)] },
        options: { scales: axes({ unit: 'days' }), plugins: { legend: { display: false }, tooltip: tooltipUnit('days') } }
      };
    }
  };

  /* ---------------------------------------------------------------- cross-filter on click */
  function monthClick(d, el) { return { key: 'month', value: data.months[el.index], label: d.labels[el.index] }; }
  function byIndex(key) {
    return function (d, el) { var id = d.ids && d.ids[el.index]; return id === null || id === undefined ? null : { key: key, value: id, label: d.labels[el.index] }; };
  }
  function bySeries(key) {
    return function (d, el) { var s = d.series[el.datasetIndex]; return s && s.id !== null && s.id !== undefined ? { key: key, value: s.id, label: s.name } : null; };
  }
  var CLICK = {
    target: monthClick, cumulative: monthClick, cost: monthClick, turnaround: monthClick, pillar_trend: monthClick,
    dept_pillar: byIndex('cell'), cost_share: byIndex('cell'),
    by_dept: bySeries('cell'), by_pillar: bySeries('pillar'),
    dept_total: byIndex('cell'), hd_dept: byIndex('cell'), cost_dept: byIndex('cell'),
    pillar_share: byIndex('pillar'), themes: byIndex('theme'), pqcdsm: byIndex('letter'), people: byIndex('who'),
    dept_bubble: byIndex('cell')
  };

  function monthBounds() {
    var o = form.elements.from.options;
    return { first: o[0].value, last: o[o.length - 1].value };
  }

  function setField(key, value, label) {
    var el = form.elements[key];
    if (!el) return;
    value = value === null || value === undefined ? '' : String(value);
    if (el.tagName === 'SELECT' && value && !Array.prototype.some.call(el.options, function (o) { return o.value === value; })) {
      el.add(new Option(label || value, value));        // e.g. a department that is now inactive
    }
    el.value = value;
  }

  function toggleFilter(act) {
    if (opts.printMode || !act) return;
    if (act.key === 'month') {
      var b = monthBounds(), only = form.elements.from.value === act.value && form.elements.to.value === act.value;
      setField('from', only ? b.first : act.value);
      setField('to', only ? b.last : act.value);
    } else {
      var same = String(form.elements[act.key].value) === String(act.value);
      setField(act.key, same ? '' : act.value, act.label);
    }
    apply();
  }

  /* Set several filters at once (grid circle = department + pillar). Same circle again clears them. */
  function toggleFilters(acts) {
    if (opts.printMode || !acts.length) return;
    var same = acts.every(function (a) { return String(form.elements[a.key].value) === String(a.value); });
    acts.forEach(function (a) { setField(a.key, same ? '' : a.value, a.label); });
    apply();
  }

  /* ---------------------------------------------------------------- filters, chips, URL */
  function filterValues() {
    if (!form) return opts.initialFilters;
    var f = {};
    ['fy', 'from', 'to', 'cell', 'pillar', 'theme', 'letter', 'who'].forEach(function (k) { f[k] = form.elements[k].value; });
    return f;
  }
  function queryString(f) {
    var p = new URLSearchParams();
    Object.keys(f).forEach(function (k) { if (f[k]) p.set(k, f[k]); });
    return p.toString();
  }
  function optionText(key) { var el = form.elements[key]; return el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : el.value; }

  function renderChips() {
    var box = $('chips'), f = filterValues(), b = monthBounds(), removable = 0;
    box.innerHTML = '';
    function chip(text, onClear) {
      var el = document.createElement(onClear ? 'button' : 'span');
      el.className = 'filter-chip' + (onClear ? ' removable' : '');
      el.textContent = text;
      if (onClear) {
        el.type = 'button';
        el.title = T('Remove this filter');
        el.setAttribute('aria-label', T('Remove filter {name}', { name: text }));
        var x = document.createElement('span'); x.setAttribute('aria-hidden', 'true'); x.textContent = ' ×'; el.appendChild(x);
        el.addEventListener('click', function () { onClear(); apply(); });
        removable++;
      }
      box.appendChild(el);
    }
    chip(optionText('fy'));
    if (f.from !== b.first || f.to !== b.last) {
      chip(T('Months: {value}', { value: optionText('from') + (f.from !== f.to ? ' – ' + optionText('to') : '') }),
           function () { setField('from', b.first); setField('to', b.last); });
    }
    ['cell', 'pillar', 'theme', 'letter'].forEach(function (k) {
      if (f[k]) chip(FILTER_LABEL[k] + ': ' + optionText(k), function () { setField(k, ''); });
    });
    if (f.who) chip(FILTER_LABEL.who + ': ' + f.who, function () { setField('who', ''); });
    if (removable > 1) {
      var all = document.createElement('button');
      all.type = 'button'; all.className = 'btn btn-link btn-sm p-0 ms-1'; all.textContent = T('Clear all');
      all.addEventListener('click', resetFilters);
      box.appendChild(all);
    }
    // Department buttons show which one is on
    document.querySelectorAll('.dept-tile').forEach(function (b) {
      var on = b.dataset.cell === String(f.cell || '');
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    // Drill-through to the register with the same filters
    var r = { fy: f.fy, cell: f.cell, pillar: f.pillar, theme: f.theme, letter: f.letter, who: f.who };
    if (f.from === f.to) r.month = f.from;
    $('drillLink').href = opts.registerUrl + '?' + queryString(r);
  }

  function resetFilters() {
    var b = monthBounds();
    ['cell', 'pillar', 'theme', 'letter', 'who'].forEach(function (k) { setField(k, ''); });
    setField('from', b.first); setField('to', b.last);
    apply();
  }

  function apply() {
    var qs = queryString(filterValues());
    history.replaceState(null, '', opts.pageUrl + (qs ? '?' + qs : '') + location.hash);
    if ($('pdfLink') && opts.pdfUrl) $('pdfLink').href = opts.pdfUrl + (qs ? '?' + qs : '');
    renderChips();
    refresh(false, false);
  }

  /* ---------------------------------------------------------------- live status */
  function setLive(state) {
    var b = $('liveBadge');
    if (!b) return;
    b.className = 'live-badge ' + state;
    setText('liveText', { live: T('LIVE'), updating: T('Updating…'), offline: T('Offline – retrying'), paused: T('Paused') }[state] || state);
  }

  function getJson(url, background) {
    return fetch(url, { credentials: 'same-origin', cache: 'no-store', headers: background ? { 'X-Background': '1' } : {} })
      .then(function (r) {
        if (r.status === 401) { window.location.reload(); throw new Error('logged out'); }
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      });
  }

  function refresh(background, changed) {
    var mine = ++seq;
    if (!background) setLive('updating');
    busy = true;
    var qs = queryString(filterValues());
    return getJson(opts.dataUrl + (qs ? '?' + qs : ''), background).then(function (j) {
      if (mine !== seq) return;                 // a newer request was started meanwhile
      render(j, changed);
      lastFull = Date.now();
      if (!opts.printMode) setLive(document.hidden ? 'paused' : 'live');
    }).catch(function (e) {
      if (mine === seq && !opts.printMode) setLive('offline');
      if (opts.printMode) throw e;
    }).then(function () {
      if (mine === seq) busy = false;
      var shell = document.querySelector('.dash-loading');      // grey placeholders until the first answer
      if (shell) shell.classList.remove('dash-loading');
    });
  }

  function poll() {
    if (document.hidden || busy) return;
    getJson(opts.versionUrl, true).then(function (j) {
      if (data && j.v !== data.version) refresh(true, true);
      else if (Date.now() - lastFull > FULL_REFRESH_MS) refresh(true, false);   // keeps "this month" / ageing fresh
      else setLive('live');
    }).catch(function () { setLive('offline'); });
  }

  /* ---------------------------------------------------------------- rendering */
  function hasData(d) {
    return d.labels.length && d.series.some(function (s) { return s.data.some(function (v) { return v; }); });
  }

  function pageVisible(pid) { var el = $('page_' + pid); return el && !el.classList.contains('d-none'); }

  function drawChart(id, animate) {
    var d = data.charts[id], canvas = $('c_' + id);
    if (!canvas || !d) return;
    var empty = id === 'gauge' ? d.pct === null : !hasData(d);
    if (id === 'gauge') {
      $('e_gauge').textContent = d.hidden ? T('Targets are plant-wide – clear the filters to compare') : T('Set monthly targets in Settings');
    }
    setTakeaway(id, empty ? '' : takeaway(id, d));
    $('e_' + id).classList.toggle('d-none', !empty);
    canvas.parentElement.classList.toggle('d-none', empty);
    $('t_' + id).innerHTML = tableHtml(id, d);
    var cfg = BUILDERS[id](d);
    if (charts[id]) {                           // live update: animate from old to new values
      charts[id].$d = d;
      charts[id].data = cfg.data;
      charts[id].update(animate ? undefined : 'none');
      return;
    }
    if (opts.printMode) cfg.options.animation = false;
    cfg.options.onClick = function (evt, els, chart) {
      if (els.length && CLICK[id]) toggleFilter(CLICK[id](chart.$d, els[0]));
    };
    cfg.options.onHover = function (evt, els, chart) {
      chart.canvas.style.cursor = els.length && CLICK[id] && !opts.printMode ? 'pointer' : 'default';
    };
    var chart = new Chart(canvas, cfg);
    chart.$d = d;
    charts[id] = chart;
  }

  function render(j, changed) {
    var old = data;
    data = j;
    j.charts.target.started = j.charts.cumulative.series[0].data.map(function (v) { return v !== null; });
    j.charts.gauge = gaugeData(j);
    j.charts.dept_bubble = bubbleData(j);
    renderKpis(j, old);
    renderInsights(j);
    Object.keys(CHART_PAGE).forEach(function (id) {
      if (opts.printMode || pageVisible(CHART_PAGE[id])) { drawChart(id, changed); delete dirty[id]; }
      else dirty[id] = true;                    // drawn when its page is opened (correct size)
    });
    if (opts.printMode || pageVisible('overview')) { renderTree(); delete dirty.__tree; } else dirty.__tree = true;
    renderScorecard();
    renderHeatmap();
    renderLatest(old);
    var t = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    setText('lastUpdated', T('Updated {time}', { time: t }) + (changed ? ' · ' + T('new data') : ''));
    if (opts.printMode) {
      var parts = ['FY ' + j.fy_label, j.period];
      var f = j.filters;
      if (f.cell || f.pillar || f.theme || f.letter || f.who) parts.push('filtered');
      setText('printPeriod', parts.join(' · ') + ' · printed ' + new Date().toLocaleString('en-IN'));
    }
  }

  function setKpi(key, value, sub, old, title) {
    var el = $('k_' + key);
    if (!el) return;
    if (old !== undefined && el.textContent !== value && el.textContent !== '–') {
      var card = el.closest('.stat-card');
      card.classList.remove('kpi-flash'); void card.offsetWidth; card.classList.add('kpi-flash');
    }
    el.textContent = value;
    el.title = title || '';
    setText('ks_' + key, sub || '');
  }

  function renderKpis(j, old) {
    var k = j.kpi, o = old ? 1 : undefined;
    var delta = '', trend = '';
    if (k.prev_total) {
      var p = pct(k.total - k.prev_total, k.prev_total);
      trend = p >= 0 ? 'up' : 'down';
      delta = (p >= 0 ? '▲ ' : '▼ ') + T(p >= 0 ? '{p}% more than the same months of FY {fy} ({n})' : '{p}% less than the same months of FY {fy} ({n})',
                                        { p: Math.abs(p), fy: k.prev_label, n: fmt(k.prev_total) });
    } else {
      delta = T('No kaizens in same months FY {fy}', { fy: k.prev_label });
    }
    setText('kl_total', T('Approved kaizens · FY {fy}', { fy: j.fy_label }));
    setKpi('total', fmt(k.total), delta, o);
    $('ks_total').classList.toggle('trend-up', trend === 'up');
    $('ks_total').classList.toggle('trend-down', trend === 'down');
    setText('kl_this_month', T('This month ({month})', { month: k.this_month_label }));
    var noTarget = k.target_hidden ? T('Targets are plant-wide – clear the filters to compare') : T('Set monthly targets in Settings');
    setKpi('this_month', fmt(k.this_month), k.this_month_target ? T('Monthly target {value}', { value: fmt(k.this_month_target) })
                                            : (k.target_hidden ? T('Target is plant-wide') : T('No target set for this month')), o);
    setKpi('achieved', k.achieved_pct === null ? '–' : k.achieved_pct + '%',
           k.target_sum ? T('Kaizen + HD {value} of target {target}', { value: fmt(k.total + k.hd_impl), target: fmt(k.target_sum) }) : noTarget, o);
    setText('s_target', k.target_hidden
      ? T('Bars: kaizens and HD implemented · target hidden because targets are set for the whole plant')
      : T('Coloured bar: kaizens + HD done · pale bar: target · % of target above each month that has started'));
    setText('s_cumulative', k.target_hidden ? T('Running total from the first selected month · target hidden (plant-wide)')
                                            : T('Running total from the first selected month'));
    setKpi('hd_impl', fmt(k.hd_impl), T('of {n} applicable', { n: fmt(k.hd_app) }) +
           (k.hd_app ? ' · ' + T('{p}% done', { p: pct(k.hd_impl, k.hd_app) }) : ''), o);
    setKpi('mp', fmt(k.mp), T('{n} forwarded to DM', { n: fmt(k.mp_fwd) }), o);
    setKpi('saved', money(k.saved), T('Cost incurred {value}', { value: money(k.incurred) }) + (k.incurred > 0 ? ' · ' + T('return {value}×', { value: (k.saved / k.incurred).toFixed(1) }) : ''), o, inr(k.saved));
    setKpi('implementers', fmt(k.implementers), k.implementers ? T('{n} kaizens per person', { n: (k.total / k.implementers).toFixed(1) }) : '', o);
    setKpi('pending', fmt(k.pending), T('{n} returned', { n: fmt(k.returned) }) + ' · ' +
           (k.avg_days === null ? T('no approval time yet') : T('avg {n} days to approve', { n: k.avg_days })), o);
  }

  /* ---------- Department scorecard (sortable table with data bars) ---------- */
  var SCORE_COLS = [
    ['name', T('Department'), 'text'], ['kaizens', T('Kaizens'), 'bar'], ['share', T('Share'), 'pct'],
    ['hd_app', T('HD applicable'), 'num'], ['hd_impl', T('HD implemented'), 'num'], ['hd_pct', T('HD done'), 'pct'],
    ['mp', T('MP-worthy'), 'num'], ['saved', T('Cost saved / yr'), 'inr'], ['incurred', T('Cost incurred'), 'inr'],
    ['implementers', T('Implementers'), 'num'], ['avg_days', T('Avg days to approve'), 'days']
  ];
  function renderScorecard() {
    var box = $('h_scorecard');
    if (!box) return;
    var rows = data.tables.scorecard.map(function (r) { return Object.assign({}, r); });
    var total = sum(rows.map(function (r) { return r.kaizens; }));
    var max = Math.max.apply(null, rows.map(function (r) { return r.kaizens; }).concat([1]));
    rows.forEach(function (r) { r.share = pct(r.kaizens, total); r.hd_pct = r.hd_app ? pct(r.hd_impl, r.hd_app) : null; });
    rows.sort(function (a, b) {
      var x = a[sortKey], y = b[sortKey];
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (typeof x === 'string' ? x.localeCompare(y) : x - y) * sortDir;
    });
    if (!rows.length) { box.innerHTML = '<div class="text-muted small text-center py-3">No data for these filters.</div>'; return; }
    function cell(r, c) {
      var v = r[c[0]];
      if (c[2] === 'text') return '<th scope="row" class="fw-normal">' + esc(v) + '</th>';
      if (c[2] === 'bar') return '<td class="text-end"><div class="databar"><span style="width:' + Math.round(v * 100 / max) + '%"></span><b>' + fmt(v) + '</b></div></td>';
      if (c[2] === 'pct') return '<td class="text-end">' + (v === null ? '–' : v + '%') + '</td>';
      if (c[2] === 'inr') return '<td class="text-end" title="' + esc(inr(v)) + '">' + money(v) + '</td>';
      if (c[2] === 'days') return '<td class="text-end">' + (v === null ? '–' : Number(v).toFixed(1)) + '</td>';
      return '<td class="text-end">' + fmt(v) + '</td>';
    }
    var h = '<table class="table table-sm table-hover align-middle scorecard mb-0"><thead><tr>';
    SCORE_COLS.forEach(function (c) {
      var active = c[0] === sortKey, arrow = active ? (sortDir < 0 ? ' ▼' : ' ▲') : '';
      h += '<th class="' + (c[2] === 'text' ? '' : 'text-end') + '" aria-sort="' + (active ? (sortDir < 0 ? 'descending' : 'ascending') : 'none') + '">' +
           '<button type="button" class="sort-btn" data-sort="' + c[0] + '">' + esc(c[1]) + arrow + '</button></th>';
    });
    h += '</tr></thead><tbody>';
    rows.forEach(function (r) {
      var clickable = r.id !== null && r.id !== undefined;
      h += '<tr' + (clickable ? ' class="click-row" tabindex="0" data-key="cell" data-id="' + r.id + '" data-label="' + esc(r.name) + '"' : '') + '>';
      SCORE_COLS.forEach(function (c) { h += cell(r, c); });
      h += '</tr>';
    });
    var t = { kaizens: total, hd_app: 0, hd_impl: 0, mp: 0, saved: 0, incurred: 0 };
    rows.forEach(function (r) { ['hd_app', 'hd_impl', 'mp', 'saved', 'incurred'].forEach(function (k) { t[k] += r[k] || 0; }); });
    h += '<tr class="fw-semibold table-light"><th scope="row">Total</th><td class="text-end">' + fmt(total) + '</td><td class="text-end">100%</td>' +
         '<td class="text-end">' + fmt(t.hd_app) + '</td><td class="text-end">' + fmt(t.hd_impl) + '</td>' +
         '<td class="text-end">' + (t.hd_app ? pct(t.hd_impl, t.hd_app) + '%' : '–') + '</td><td class="text-end">' + fmt(t.mp) + '</td>' +
         '<td class="text-end" title="' + esc(inr(t.saved)) + '">' + money(t.saved) + '</td><td class="text-end" title="' + esc(inr(t.incurred)) + '">' + money(t.incurred) + '</td>' +
         '<td class="text-end">' + fmt(data.kpi.implementers) + '</td><td class="text-end">' + (data.kpi.avg_days === null ? '–' : Number(data.kpi.avg_days).toFixed(1)) + '</td></tr>';
    box.innerHTML = h + '</tbody></table>';
  }

  /* ---------- Department x month heatmap ---------- */
  function renderHeatmap() {
    var box = $('h_heatmap');
    if (!box) return;
    var hm = data.tables.heatmap, max = 1;
    hm.rows.forEach(function (r) { r.data.forEach(function (v) { if (v > max) max = v; }); });
    if (!hm.rows.length) { box.innerHTML = '<div class="text-muted small text-center py-3">No data for these filters.</div>'; return; }
    var h = '<table class="table table-sm heatmap mb-1"><thead><tr><th>Department</th>';
    hm.labels.forEach(function (l, i) {
      h += '<th class="text-center"><button type="button" class="sort-btn js-filter" data-key="month" data-id="' + esc(hm.months[i]) + '" data-label="' + esc(l) + '">' + esc(l) + '</button></th>';
    });
    h += '<th class="text-end">Total</th></tr></thead><tbody>';
    var colTotals = hm.labels.map(function () { return 0; });
    hm.rows.forEach(function (r) {
      var clickable = r.id !== null && r.id !== undefined;
      h += '<tr><th scope="row" class="fw-normal text-nowrap">' + (clickable
        ? '<button type="button" class="sort-btn js-filter" data-key="cell" data-id="' + r.id + '" data-label="' + esc(r.name) + '">' + esc(r.name) + '</button>'
        : esc(r.name)) + '</th>';
      r.data.forEach(function (v, i) {
        colTotals[i] += v;
        var level = v ? Math.min(SEQ.length - 1, Math.ceil(v * (SEQ.length - 1) / max)) : -1;
        var style = level >= 0 ? ' style="background:' + SEQ[level] + ';color:' + (level >= 4 ? '#fff' : INK) + '"' : '';
        h += '<td class="text-center"' + style + ' title="' + esc(r.name + ' · ' + hm.labels[i] + ': ' + v + ' kaizens') + '">' + (v || '') + '</td>';
      });
      h += '<td class="text-end fw-semibold">' + fmt(sum(r.data)) + '</td></tr>';
    });
    h += '<tr class="fw-semibold table-light"><th scope="row">Total</th>';
    colTotals.forEach(function (v) { h += '<td class="text-center">' + fmt(v) + '</td>'; });
    h += '<td class="text-end">' + fmt(sum(colTotals)) + '</td></tr></tbody></table>';
    h += '<div class="heat-legend small text-muted">Fewer ' + SEQ.map(function (c) { return '<i style="background:' + c + '"></i>'; }).join('') + ' More</div>';
    box.innerHTML = h;
  }

  /* ---------- Latest approved kaizens (live feed) ---------- */
  function renderLatest(old) {
    var box = $('h_latest');
    if (!box) return;
    var rows = data.tables.latest, seen = {};
    if (old) old.tables.latest.forEach(function (r) { seen[r.id] = 1; });
    if (!rows.length) { box.innerHTML = '<div class="text-muted small text-center py-3">No approved kaizens for these filters.</div>'; return; }
    var h = '<table class="table table-sm align-middle latest mb-0"><thead><tr><th>Kaizen</th><th>Date</th><th>Dept.</th><th>Idea</th><th>By</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var url = opts.kaizenUrl.replace(/0$/, String(r.id));
      h += '<tr class="' + (old && !seen[r.id] ? 'row-new' : '') + '"><td class="text-nowrap">' +
           (opts.printMode ? esc(r.no || ('#' + r.id)) : '<a href="' + esc(url) + '">' + esc(r.no || ('#' + r.id)) + '</a>') + '</td>' +
           '<td class="text-nowrap small">' + esc(niceDate(r.impl_date)) + '</td><td class="small">' + esc(r.cell) + '</td>' +
           '<td class="small idea-cell">' + esc(r.idea) + '</td><td class="small">' + esc(r.who) + '</td></tr>';
    });
    box.innerHTML = h + '</tbody></table>';
  }

  /* ---------- Department x pillar grid (plain HTML, no extra library) ---------- */
  var TREE_MAX = 12;               // more departments than this: the smallest are joined as "Other"

  function treeGroups() {
    var rows = (data.tables.dept_tree || []).filter(function (r) { return r.n > 0; });
    if (rows.length <= TREE_MAX + 1) return rows;
    var keep = rows.slice(0, TREE_MAX), rest = rows.slice(TREE_MAX), kids = {};
    rest.forEach(function (r) { r.children.forEach(function (c) {
      kids[c.name] = kids[c.name] || { name: c.name, id: c.id, n: 0 }; kids[c.name].n += c.n;
    }); });
    keep.push({ name: T('Other'), id: null, n: sum(rest.map(function (r) { return r.n; })),
                children: Object.keys(kids).map(function (k) { return kids[k]; }).sort(function (a, b) { return b.n - a.n; }) });
    return keep;
  }

  /* Department x pillar grid: one row per department, one column per pillar, a soft circle per cell
     (bigger = more kaizens, pillar colour). Click a circle, a department or a pillar to filter. */
  function renderTree() {
    var box = $('c_dept_tree');
    if (!box) return;
    var groups = treeGroups(), empty = !groups.length;
    $('e_dept_tree').classList.toggle('d-none', !empty);
    box.classList.toggle('d-none', empty);
    $('t_dept_tree').innerHTML = treeTable();
    if (empty) { box.innerHTML = ''; return; }
    var names = [], ids = {}, order = data.charts.pillar_share.labels || [];
    groups.forEach(function (g) { g.children.forEach(function (c) {
      if (names.indexOf(c.name) < 0) names.push(c.name);
      ids[c.name] = c.id;
    }); });
    var rank = function (n) { var i = order.indexOf(n); return i < 0 ? 99 : i; };
    names.sort(function (a, b) { return rank(a) - rank(b); });
    var max = 1, colTot = {}, grand = 0, maxRow = 1;
    groups.forEach(function (g) {
      grand += g.n; maxRow = Math.max(maxRow, g.n);
      g.children.forEach(function (c) { max = Math.max(max, c.n); colTot[c.name] = (colTot[c.name] || 0) + c.n; });
    });
    var has = function (v) { return v !== null && v !== undefined; };
    var h = '<table class="dpm"><thead><tr><th class="dpm-corner" scope="col">' + esc(T('Department')) + '</th>';
    names.forEach(function (n, ci) {
      var col = colourFor('dept_tree', n), tip = n + ': ' + fmt(colTot[n]) + ' ' + T('Kaizens');
      h += '<th scope="col" data-col="' + ci + '"><button type="button" class="dpm-pillar"' +
           (has(ids[n]) ? ' data-pillar="' + ids[n] + '" data-pname="' + esc(n) + '"' : ' disabled') +
           ' data-col="' + ci + '" data-tip="' + esc(tip) + '"><i style="background:' + col + '"></i>' + esc(n) + '</button></th>';
    });
    h += '<th class="dpm-tot" scope="col">' + esc(T('Total')) + '</th></tr></thead><tbody>';
    groups.forEach(function (g) {
      var by = {}, clickDept = has(g.id);
      g.children.forEach(function (c) { by[c.name] = c; });
      var dTip = g.name + ': ' + fmt(g.n) + ' ' + T('Kaizens');
      h += '<tr><th scope="row"><button type="button" class="dpm-dept"' +
           (clickDept ? ' data-cell="' + g.id + '" data-dept="' + esc(g.name) + '"' : ' disabled') +
           ' data-tip="' + esc(dTip) + '">' + esc(g.name) + '</button></th>';
      names.forEach(function (n, ci) {
        var c = by[n];
        if (!c || !c.n) { h += '<td data-col="' + ci + '"><span class="dpm-none" aria-hidden="true"></span></td>'; return; }
        var col = colourFor('dept_tree', n), size = Math.round(18 + 22 * Math.sqrt(c.n / max));
        var tip = g.name + ' · ' + n + ': ' + fmt(c.n) + ' ' + T('Kaizens') + ' (' + pct(c.n, g.n) + '%)';
        var attrs = (clickDept ? ' data-cell="' + g.id + '" data-dept="' + esc(g.name) + '"' : '') +
                    (has(c.id) ? ' data-pillar="' + c.id + '" data-pname="' + esc(n) + '"' : '');
        h += '<td data-col="' + ci + '"><button type="button" class="dpm-dot" data-col="' + ci + '"' + attrs +
             ' style="width:' + size + 'px;height:' + size + 'px;background:' + hexA(col, 0.2) + ';border-color:' + col +
             (size < 26 ? ';font-size:11px' : '') + '" data-tip="' + esc(tip) + '" aria-label="' + esc(tip) + '">' + fmt(c.n) + '</button></td>';
      });
      h += '<td class="dpm-tot"><span class="dpm-bar"><i style="width:' + Math.max(4, pct(g.n, maxRow)) + '%"></i></span><b>' +
           fmt(g.n) + '</b></td></tr>';
    });
    h += '</tbody><tfoot><tr><th scope="row">' + esc(T('Total')) + '</th>';
    names.forEach(function (n, ci) { h += '<td data-col="' + ci + '">' + fmt(colTot[n]) + '</td>'; });
    h += '<td class="dpm-tot"><b>' + fmt(grand) + '</b></td></tr></tfoot></table>';
    box.innerHTML = h + '<div class="tm-tip" hidden></div>';
  }

  /* Hover: light up the row and the pillar column of the cell under the mouse */
  function matrixHover(box, el) {
    box.querySelectorAll('.is-hot').forEach(function (x) { x.classList.remove('is-hot'); });
    if (!el) return;
    var col = el.getAttribute('data-col'), row = el.closest('tbody tr');
    if (row) row.classList.add('is-hot');
    if (col !== null) box.querySelectorAll('[data-col="' + col + '"]').forEach(function (x) {
      if (x.tagName === 'TD' || x.tagName === 'TH') x.classList.add('is-hot');
    });
  }

  function treeTable() {
    var rows = data.tables.dept_tree || [], names = [];
    rows.forEach(function (r) { r.children.forEach(function (c) { if (names.indexOf(c.name) < 0) names.push(c.name); }); });
    var h = '<table class="table table-sm table-bordered mt-2 mb-0"><thead><tr><th>' + esc(T('Department')) + '</th>';
    names.forEach(function (n) { h += '<th class="text-end">' + esc(n) + '</th>'; });
    h += '<th class="text-end">' + esc(T('Total: {value}', { value: '' }).replace(/[:\s]+$/, '')) + '</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var by = {};
      r.children.forEach(function (c) { by[c.name] = c.n; });
      h += '<tr><th class="fw-normal">' + esc(r.name) + '</th>';
      names.forEach(function (n) { h += '<td class="text-end">' + fmt(by[n] || 0) + '</td>'; });
      h += '<td class="text-end fw-semibold">' + fmt(r.n) + '</td></tr>';
    });
    return h + '</tbody></table>';
  }

  /* ---------------------------------------------------------------- plain-word explanations */
  /* The gauge and the bubble chart are made here from numbers the server already sends. */
  function gaugeData(j) {
    var k = j.kpi, done = k.total + k.hd_impl;
    return { labels: [T('Kaizen + HD done'), T('Target till this month'), T('Full-year target')],
             series: [{ name: T('Number'), data: [done, k.target_to_date || null, k.target_sum || null] }],
             pct: k.to_date_pct, hidden: k.target_hidden, done: done, toDate: k.target_to_date, full: k.target_sum };
  }
  function bubbleData(j) {
    var rows = j.tables.scorecard.filter(function (r) { return r.kaizens > 0; });
    return { labels: rows.map(function (r) { return r.name; }), ids: rows.map(function (r) { return r.id; }),
             series: [{ name: T('Kaizens'), data: rows.map(function (r) { return r.kaizens; }) },
                      { name: T('Cost saved / year (₹)'), unit: 'inr', data: rows.map(function (r) { return r.saved; }) },
                      { name: T('Implementers'), data: rows.map(function (r) { return r.implementers; }) }] };
  }

  function b(v) { return '<b>' + v + '</b>'; }
  function ratio(r) { return r >= 10 ? fmt(r) : r.toFixed(1); }     // 240 / 3.5
  /* Index of the biggest value (optionally only where an id exists, so "Other" never "wins"). */
  function topIndex(arr, ids) {
    var best = -1;
    arr.forEach(function (v, i) {
      if (ids && (ids[i] === null || ids[i] === undefined)) return;
      if ((v || 0) > 0 && (best < 0 || v > arr[best])) best = i;
    });
    return best;
  }
  function monthTotals(d) { return d.labels.map(function (l, i) { return sum(d.series.map(function (s) { return s.data[i]; })); }); }

  /* One short sentence under a chart: what to take away from it. Returns HTML ('' = nothing to say). */
  function takeaway(id, d) {
    var s0 = d.series[0] ? d.series[0].data : [], i, tot;
    switch (id) {
      case 'gauge':
        return T('Done {done} against {target} planned till now. Full-year target: {full}.',
                 { done: b(fmt(d.done)), target: b(fmt(d.toDate)), full: b(fmt(d.full)) });
      case 'target':
        var mt = monthTotals(d); i = topIndex(mt);
        if (i < 0) return '';
        var started = data.charts.cumulative.series[0].data;     // null = month not started yet
        var withT = d.target.filter(function (t, n) { return t && started[n] !== null; }).length,
            hit = d.target.filter(function (t, n) { return t && started[n] !== null && d.pct[n] >= 100; }).length;
        return T('Best month: {month} with {n} (kaizen + HD).', { month: b(esc(d.labels[i])), n: b(fmt(mt[i])) }) +
               (withT ? ' ' + T('Target reached in {a} of {b} months.', { a: b(hit), b: b(withT) }) : '');
      case 'cumulative':
        var last = -1; s0.forEach(function (v, n) { if (v !== null) last = n; });
        if (last < 0) return '';
        var t = d.series[1] && d.series[1].data[last];
        return t ? T('So far {a} done against {t} planned.', { a: b(fmt(s0[last])), t: b(fmt(t)) })
                 : T('So far {a} done.', { a: b(fmt(s0[last])) });
      case 'dept_total': case 'pillar_share': case 'themes': case 'people': case 'pqcdsm':
        i = topIndex(s0, id === 'themes' || id === 'people' ? null : d.ids); tot = sum(s0);
        if (i < 0) return '';
        var lab = b(esc(d.labels[i])), n = b(fmt(s0[i])), p = b(pct(s0[i], tot) + '%');
        return id === 'dept_total' ? T('{label} leads with {n} kaizens ({p} of all).', { label: lab, n: n, p: p })
             : id === 'pillar_share' ? T('{label} is the biggest pillar: {n} kaizens ({p}).', { label: lab, n: n, p: p })
             : id === 'themes' ? T('Most common theme: {label} ({n} kaizens).', { label: lab, n: n })
             : id === 'people' ? T('Top implementer: {label} with {n} kaizens.', { label: lab, n: n })
             : T('Most kaizens improve {label} ({n}).', { label: lab, n: n });
      case 'dept_pillar':
        var bi = -1, bs = -1, bv = 0;
        d.series.forEach(function (s, si) { s.data.forEach(function (v, li) { if (v > bv) { bv = v; bi = li; bs = si; } }); });
        return bi < 0 ? '' : T('Biggest block: {dept} – {pillar} ({n} kaizens).',
                               { dept: b(esc(d.labels[bi])), pillar: b(esc(d.series[bs].name)), n: b(fmt(bv)) });
      case 'cost_share': case 'cost_dept':
        i = topIndex(s0, d.ids); tot = sum(s0);
        return i < 0 ? '' : T('{label} saves the most: {money} a year ({p} of the total).',
                              { label: b(esc(d.labels[i])), money: b(money(s0[i])), p: b(pct(s0[i], tot) + '%') });
      case 'dept_bubble':
        i = topIndex(d.series[1].data);
        return i < 0 ? T('No cost saving entered yet.')
             : T('{label} saves the most money: {money} a year from {n} kaizens.',
                 { label: b(esc(d.labels[i])), money: b(money(d.series[1].data[i])), n: b(fmt(s0[i])) });
      case 'pillar_trend': case 'by_pillar': case 'by_dept':
        var tt = monthTotals(d); i = topIndex(tt);
        return i < 0 ? '' : T('Busiest month: {month} with {n} kaizens.', { month: b(esc(d.labels[i])), n: b(fmt(tt[i])) });
      case 'hd_dept':
        var app = sum(s0), done = sum(d.series[1].data); i = topIndex(d.series[1].data, d.ids);
        return T('{a} of {b} applicable HD done ({p}).', { a: b(fmt(done)), b: b(fmt(app)), p: b(pct(done, app) + '%') }) +
               (i < 0 ? '' : ' ' + T('Most done by {label}.', { label: b(esc(d.labels[i])) }));
      case 'mp_funnel':
        return T('{a} of {b} approved kaizens are MP-worthy; {c} forwarded to DM.',
                 { a: b(fmt(s0[1])), b: b(fmt(s0[0])), c: b(fmt(s0[2])) });
      case 'cost':
        var inc = sum(s0), sav = sum(d.series[1].data);
        return T('Total: {saved} saved a year, for {spent} spent.', { saved: b(money(sav)), spent: b(money(inc)) });
      case 'improvement':
        i = topIndex(s0);
        return i < 0 ? '' : T('Biggest typical improvement: {label} ({p}).', { label: b(esc(d.labels[i])), p: b(s0[i] + '%') });
      case 'status':
        return T('{a} approved · {w} waiting · {r} returned.', { w: b(fmt(s0[0])), a: b(fmt(s0[1])), r: b(fmt(s0[2])) });
      case 'ageing':
        tot = sum(s0); var old = sum(s0.slice(2));
        return T('{n} waiting in total; {o} of them for more than 7 days.', { n: b(fmt(tot)), o: b(fmt(old)) });
      case 'turnaround':
        return data.kpi.avg_days === null ? '' : T('On average a kaizen is approved in {n} days.', { n: b(data.kpi.avg_days) });
    }
    return '';
  }
  function setTakeaway(id, html) {
    var el = $('w_' + id);
    if (!el) return;
    el.innerHTML = html ? svg('bulb', 15) + '<span>' + html + '</span>' : '';
    el.hidden = !html;
  }

  /* "What the numbers say": 6–9 short sentences a manager can read out in a meeting. */
  function renderInsights(j) {
    var box = $('insights');
    if (!box) return;
    var k = j.kpi, c = j.charts, out = [], i;
    function add(tone, ico, html) { out.push('<li class="ins-' + tone + '"><span class="ins-ico">' + svg(ico) + '</span><span>' + html + '</span></li>'); }

    var v = $('verdict'), p = k.to_date_pct;
    if (v) {
      v.hidden = p === null || p === undefined || !k.total && !k.hd_impl && !k.target_to_date;
      v.className = 'verdict verdict-' + verdict(p);
      v.textContent = verdictText(p);
    }
    if (!k.total) {
      add('info', 'bulb', T('No approved kaizens for these filters yet.'));
      box.innerHTML = out.join('');
      return;
    }
    var line = T('{n} kaizens approved in FY {fy}.', { n: b(fmt(k.total)), fy: esc(j.fy_label) });
    if (k.prev_total) {
      var ch = pct(k.total - k.prev_total, k.prev_total);
      line += ' ' + T(ch >= 0 ? 'That is {p}% more than the same months last year ({n}).' : 'That is {p}% less than the same months last year ({n}).',
                      { p: b(Math.abs(ch)), n: fmt(k.prev_total) });
      add(ch >= 0 ? 'good' : 'warn', ch >= 0 ? 'trend' : 'down', line);
    } else add('info', 'trend', line);

    if (p !== null && p !== undefined) {
      add(verdict(p) === 'good' ? 'good' : verdict(p) === 'warn' ? 'warn' : 'bad', 'target',
          T('Target till now: {done} done against {target} planned ({p}). {verdict}.',
            { done: b(fmt(k.total + k.hd_impl)), target: b(fmt(k.target_to_date)), p: b(p + '%'), verdict: verdictText(p) }));
    } else {
      add('info', 'target', k.target_hidden ? T('Targets are plant-wide – clear the filters to compare') : T('Set monthly targets in Settings'));
    }

    var dt = c.dept_total; i = topIndex(dt.series[0].data, dt.ids);
    if (i >= 0 && dt.labels.length > 1) {
      add('info', 'factory', T('{label} leads with {n} kaizens ({p} of all).',
          { label: b(esc(dt.labels[i])), n: b(fmt(dt.series[0].data[i])), p: b(pct(dt.series[0].data[i], sum(dt.series[0].data)) + '%') }));
    }
    var ps = c.pillar_share; i = topIndex(ps.series[0].data, ps.ids);
    if (i >= 0) add('info', 'layers', T('{label} is the biggest pillar: {n} kaizens ({p}).',
          { label: b(esc(ps.labels[i])), n: b(fmt(ps.series[0].data[i])), p: b(pct(ps.series[0].data[i], sum(ps.series[0].data)) + '%') }));
    var pq = c.pqcdsm; i = topIndex(pq.series[0].data);
    if (i >= 0) add('info', 'tag', T('Most kaizens improve {label} ({n}).', { label: b(esc(pq.labels[i])), n: b(fmt(pq.series[0].data[i])) }));

    if (k.saved > 0) {
      add('good', 'rupee', T('Money saved: {saved} a year, for {spent} spent.', { saved: b(money(k.saved)), spent: b(money(k.incurred)) }) +
          (k.incurred > 0 ? ' ' + T('Every ₹ 1 spent saves ₹ {x} a year.', { x: b(ratio(k.saved / k.incurred)) }) : ''));
    } else add('info', 'rupee', T('No cost saving entered yet.'));

    if (k.hd_app) add(pct(k.hd_impl, k.hd_app) >= 80 ? 'good' : 'info', 'layers',
          T('Horizontal deployment: {a} of {b} applicable done ({p}).', { a: b(fmt(k.hd_impl)), b: b(fmt(k.hd_app)), p: b(pct(k.hd_impl, k.hd_app) + '%') }));

    if (k.implementers) {
      var pp = c.people; i = topIndex(pp.series[0].data);
      add('info', 'users', (k.implementers === 1 ? T('1 person has implemented kaizens.')
                                                 : T('{n} people have implemented kaizens.', { n: b(fmt(k.implementers)) })) +
          (i >= 0 ? ' ' + T('Top implementer: {label} with {n} kaizens.', { label: b(esc(pp.labels[i])), n: b(fmt(pp.series[0].data[i])) }) : ''));
    }
    add(k.pending ? 'warn' : 'good', 'clock', k.pending
        ? T('{n} kaizens are waiting for approval.', { n: b(fmt(k.pending)) }) +
          (k.avg_days === null ? '' : ' ' + T('On average a kaizen is approved in {n} days.', { n: b(k.avg_days) }))
        : T('Nothing is waiting for approval.'));
    box.innerHTML = out.join('');
  }

  /* ---------- "View data" table under each chart ---------- */
  function tableHtml(id, d) {
    var unit = UNIT[id];
    var h = '<table class="table table-sm table-bordered mt-2 mb-0"><thead><tr><th></th>';
    d.series.forEach(function (s) { h += '<th class="text-end">' + esc(s.name) + '</th>'; });
    if (id === 'target') h += '<th class="text-end">Target</th><th class="text-end">% achieved</th>';
    h += '</tr></thead><tbody>';
    d.labels.forEach(function (l, i) {
      h += '<tr><th class="fw-normal">' + esc(l) + '</th>';
      d.series.forEach(function (s) { h += '<td class="text-end">' + fmtUnit(s.data[i], s.unit || unit) + '</td>'; });
      if (id === 'target') h += '<td class="text-end">' + fmt(d.target[i]) + '</td><td class="text-end">' + (d.pct[i] === null ? '–' : d.pct[i] + '%') + '</td>';
      h += '</tr>';
    });
    if (d.labels.length > 1 && !NO_TOTAL[id]) {
      h += '<tr class="fw-semibold"><th>Total</th>';
      d.series.forEach(function (s) { h += '<td class="text-end">' + fmtUnit(sum(s.data), unit) + '</td>'; });
      if (id === 'target') h += '<td class="text-end">' + fmt(sum(d.target)) + '</td><td></td>';
      h += '</tr>';
    }
    return h + '</tbody></table>';
  }

  /* ---------------------------------------------------------------- pages (tabs) and TV mode */
  function showPage(pid) {
    if (PAGES.indexOf(pid) < 0) pid = 'overview';
    currentPage = pid;
    PAGES.forEach(function (p) {
      $('page_' + p).classList.toggle('d-none', p !== pid);
      var tab = $('tab_' + p);
      tab.classList.toggle('active', p === pid);
      tab.setAttribute('aria-selected', p === pid ? 'true' : 'false');
      tab.tabIndex = p === pid ? 0 : -1;
    });
    if (location.hash !== '#' + pid) history.replaceState(null, '', location.pathname + location.search + '#' + pid);
    if (data) Object.keys(dirty).forEach(function (id) { if (CHART_PAGE[id] === pid) { drawChart(id, false); delete dirty[id]; } });
    if (data && pid === 'overview' && dirty.__tree) { renderTree(); delete dirty.__tree; }
  }

  function setTv(on) {
    document.body.classList.toggle('tv-mode', on);
    $('tvBtn').textContent = on ? T('Exit TV mode') : T('TV mode');
    clearInterval(tvTimer);
    if (on) {
      if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
        document.documentElement.requestFullscreen().catch(function () {});
      }
      tvTimer = setInterval(function () { showPage(PAGES[(PAGES.indexOf(currentPage) + 1) % PAGES.length]); }, TV_PAGE_MS);
    } else if (document.fullscreenElement && document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }

  /* ---------------------------------------------------------------- start */
  AFPL.initDashboard = function (o) {
    opts = o;
    form = $('dashFilters');

    // "View data" buttons
    document.querySelectorAll('.js-toggle-table').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var t = $('t_' + btn.dataset.chart), open = t.classList.toggle('d-none') === false;
        btn.setAttribute('aria-expanded', open); btn.textContent = open ? T('Hide data') : T('View data');
      });
    });

    // "How to read this page" tips: shown until the user closes them once
    var help = $('dashHelp');
    if (help && !opts.printMode) {
      var closed = false;
      try { closed = localStorage.getItem('afplDashHelp') === 'closed'; } catch (e) {}
      help.hidden = closed;
      $('dashHelpClose').addEventListener('click', function () {
        help.hidden = true;
        try { localStorage.setItem('afplDashHelp', 'closed'); } catch (e) {}
      });
    }

    if (opts.printMode) {
      refresh(false, false).then(function () {
        document.querySelectorAll('.chart-table').forEach(function (t) { t.classList.add('d-none'); });
        setTimeout(function () { window.print(); }, 800);
      });
      return;
    }

    // Slicers apply instantly (the Apply button is only for browsers without JavaScript)
    document.querySelectorAll('.js-noscript-apply').forEach(function (b) { b.classList.add('d-none'); });
    form.addEventListener('submit', function (e) { e.preventDefault(); apply(); });
    form.addEventListener('change', function (e) {
      if (e.target.name === 'fy') {             // month lists differ per FY: reload the page
        form.elements.from.value = ''; form.elements.to.value = '';
        form.elements.from.disabled = form.elements.to.disabled = true;
        form.submit();
        return;
      }
      apply();
    });
    $('resetBtn').addEventListener('click', resetFilters);

    // Department buttons
    document.querySelectorAll('.dept-tile').forEach(function (b) {
      b.addEventListener('click', function () {
        if (!b.dataset.cell) { setField('cell', ''); apply(); return; }
        toggleFilter({ key: 'cell', value: b.dataset.cell, label: b.textContent.trim() });
      });
    });

    // Treemap: click a box (department + pillar) or a department heading; hover shows the numbers
    var tm = $('c_dept_tree');
    if (tm) {
      tm.addEventListener('click', function (e) {
        var b = e.target.closest('button');
        if (!b || b.disabled) return;
        var acts = [];
        if (b.dataset.cell) acts.push({ key: 'cell', value: b.dataset.cell, label: b.dataset.dept });
        if (b.dataset.pillar) acts.push({ key: 'pillar', value: b.dataset.pillar, label: b.dataset.pname });
        toggleFilters(acts);
      });
      tm.addEventListener('mousemove', function (e) {
        var tip = tm.querySelector('.tm-tip'), b = e.target.closest('[data-tip]');
        matrixHover(tm, b);
        if (!tip) return;
        if (!b) { tip.hidden = true; return; }
        tip.textContent = b.dataset.tip;
        tip.hidden = false;
        var r = tm.getBoundingClientRect(), x = e.clientX - r.left + tm.scrollLeft + 12, y = e.clientY - r.top + 12;
        if (x + tip.offsetWidth > r.width) x = Math.max(0, e.clientX - r.left - tip.offsetWidth - 12);
        if (y + tip.offsetHeight > r.height) y = Math.max(0, e.clientY - r.top - tip.offsetHeight - 12);
        tip.style.left = x + 'px'; tip.style.top = y + 'px';
      });
      tm.addEventListener('mouseleave', function () { var tip = tm.querySelector('.tm-tip'); if (tip) tip.hidden = true; matrixHover(tm, null); });
      tm.addEventListener('focusin', function (e) { matrixHover(tm, e.target.closest('[data-tip]')); });
      var rt = null;
      window.addEventListener('resize', function () {
        clearTimeout(rt);
        rt = setTimeout(function () { if (data && pageVisible('overview')) renderTree(); }, 150);
      });
    }
    $('refreshBtn').addEventListener('click', function () { refresh(false, true); });

    // Clicks inside the table visuals (scorecard rows, heatmap names / months)
    function tableFilter(el) { if (el) toggleFilter({ key: el.dataset.key, value: el.dataset.id, label: el.dataset.label }); }
    ['h_scorecard', 'h_heatmap'].forEach(function (id) {
      var box = $(id);
      box.addEventListener('click', function (e) {
        var s = e.target.closest('[data-sort]');
        if (s) { var k = s.dataset.sort; sortDir = k === sortKey ? -sortDir : (k === 'name' ? 1 : -1); sortKey = k; renderScorecard(); return; }
        tableFilter(e.target.closest('.click-row, .js-filter'));
      });
      box.addEventListener('keydown', function (e) {
        if ((e.key === 'Enter' || e.key === ' ') && e.target.classList.contains('click-row')) { e.preventDefault(); tableFilter(e.target); }
      });
    });

    // Pages
    document.querySelectorAll('.dash-tab').forEach(function (tab) {
      tab.addEventListener('click', function () { showPage(tab.dataset.page); });
      tab.addEventListener('keydown', function (e) {
        var i = PAGES.indexOf(tab.dataset.page);
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          var next = PAGES[(i + (e.key === 'ArrowRight' ? 1 : PAGES.length - 1)) % PAGES.length];
          showPage(next); $('tab_' + next).focus();
        }
      });
    });
    var start = location.hash.slice(1);
    try { if (PAGES.indexOf(start) < 0) start = sessionStorage.getItem('dashPage') || 'overview'; } catch (e) { start = 'overview'; }
    showPage(start);
    window.addEventListener('beforeunload', function () { try { sessionStorage.setItem('dashPage', currentPage); } catch (e) {} });

    // TV mode
    $('tvBtn').addEventListener('click', function () { setTv(!document.body.classList.contains('tv-mode')); });
    document.addEventListener('fullscreenchange', function () {
      if (!document.fullscreenElement && document.body.classList.contains('tv-mode')) setTv(false);
    });

    // Live updates
    renderChips();
    refresh(false, false);
    setInterval(poll, POLL_MS);
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) setLive('paused'); else poll();
    });
  };
})();
