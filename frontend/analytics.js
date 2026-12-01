/* Floor analytics report. All figures are computed from /api/analytics/sessions. */
(function () {
  'use strict';
  var S = window.Saloon || window.SaloonShared || window.S;
  var TEXT = {
    en: {
      title: 'Floor Analytics', sub: 'Completed visits recorded by the system', today: 'Today', d7: '7 days', d30: '30 days', all: 'All time',
      allTables: 'All tables', csv: 'Export CSV', clear: 'Clear history', close: 'Close', loading: 'Loading…',
      error: 'Could not load analytics. Restart the backend, then try again.', empty: 'No completed visits in this selection.',
      visits: 'Visits', guests: 'guests recorded', stay: 'Median stay', greet: 'Median greeting', reset: 'Median table reset',
      sla: 'SLA compliance', util: 'Seat utilization', utilNote: 'all tables, all time', ci: '95% CI', p90: 'P90', n: 'n',
      small: 'Small sample', vs: 'vs previous period', findings: 'Key findings',
      hourly: 'Visits by hour of day', daily: 'Visits per day', daysNote: 'latest 30 days with visits',
      greetDist: 'Greeting time distribution', stayDist: 'Stay duration distribution', heat: 'When guests arrive', heatNote: 'weekday × hour',
      target: 'target', median: 'median', perTable: 'Table comparison', table: 'Table', avgGuests: 'Avg guests',
      fPeak: 'Busiest hour: {h}, with {c} of {n} visits ({p}%).',
      fGreet: '{p}% of recorded greetings ({c} of {n}) were within the current {t} target.',
      fSlow: 'Longest median greeting: {name}, {v} (n = {n}).',
      fCover: 'Greeting time is recorded for {c} of {n} visits.',
      fSmall: 'Fewer than 30 visits: treat differences as indicative only.',
      method: 'Median = middle value. P90 = 90% of values are at or below it. SLA = visits without an overdue alert, with a Wilson 95% interval.',
      days: 'Mon,Tue,Wed,Thu,Fri,Sat,Sun', min: 'min', sec: 's'
    },
    ge: {
      title: 'დარბაზის ანალიტიკა', sub: 'სისტემის მიერ ჩაწერილი დასრულებული ვიზიტები', today: 'დღეს', d7: '7 დღე', d30: '30 დღე', all: 'სულ',
      allTables: 'ყველა მაგიდა', csv: 'CSV ექსპორტი', clear: 'ისტორიის გასუფთავება', close: 'დახურვა', loading: 'იტვირთება…',
      error: 'ანალიტიკა ვერ ჩაიტვირთა. გადატვირთეთ სერვერი და სცადეთ თავიდან.', empty: 'არჩეულ პერიოდში დასრულებული ვიზიტი არ არის.',
      visits: 'ვიზიტები', guests: 'სტუმარი', stay: 'ვიზიტის მედიანა', greet: 'მისალმების მედიანა', reset: 'დასუფთავების მედიანა',
      sla: 'SLA შესაბამისობა', util: 'ადგილების დატვირთვა', utilNote: 'ყველა მაგიდა, მთელი პერიოდი', ci: '95% ინტერვალი', p90: 'P90', n: 'n',
      small: 'მცირე ნიმუში', vs: 'წინა პერიოდთან', findings: 'მთავარი დაკვირვებები',
      hourly: 'ვიზიტები საათების მიხედვით', daily: 'ვიზიტები დღეების მიხედვით', daysNote: 'ბოლო 30 აქტიური დღე',
      greetDist: 'მისალმების დროის განაწილება', stayDist: 'ვიზიტის ხანგრძლივობის განაწილება', heat: 'როდის მოდიან სტუმრები', heatNote: 'კვირის დღე × საათი',
      target: 'ზღვარი', median: 'მედიანა', perTable: 'მაგიდების შედარება', table: 'მაგიდა', avgGuests: 'საშ. სტუმარი',
      fPeak: 'ყველაზე დატვირთული საათი: {h} — {n} ვიზიტიდან {c} ({p}%).',
      fGreet: 'ჩაწერილი მისალმებების {p}% ({n}-დან {c}) მოხდა მიმდინარე ზღვარში ({t}).',
      fSlow: 'მისალმების ყველაზე მაღალი მედიანა: {name} — {v} (n = {n}).',
      fCover: 'მისალმების დრო ჩაწერილია {n} ვიზიტიდან {c}-ში.',
      fSmall: '30-ზე ნაკლები ვიზიტია: სხვაობები მხოლოდ საორიენტაციოა.',
      method: 'მედიანა = შუა მნიშვნელობა. P90 = მნიშვნელობების 90% ამ ზღვარს არ აღემატება. SLA = ვიზიტები დაგვიანების განგაშის გარეშე, Wilson-ის 95% ინტერვალით.',
      days: 'ორშ,სამ,ოთხ,ხუთ,პარ,შაბ,კვი', min: 'წთ', sec: 'წმ'
    }
  };

  var data = { rows: [], summary: {}, threshold: 90 };
  var view = { range: 'all', table: '' };
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  var lang = function () { return localStorage.getItem('saloon_lang') === 'en' ? 'en' : (document.documentElement.lang === 'en' ? 'en' : 'ge'); };
  var T = function (k, vars) {
    var s = TEXT[lang()][k] || k;
    Object.keys(vars || {}).forEach(function (v) { s = s.split('{' + v + '}').join(vars[v]); });
    return s;
  };

  /* ---------- statistics ---------- */
  function quantile(values, q) {
    if (!values.length) return null;
    var a = values.slice().sort(function (x, y) { return x - y; });
    var pos = (a.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
    return a[lo] + (a[hi] - a[lo]) * (pos - lo);
  }
  function wilson(k, n) {
    var z = 1.96, p = k / n, d = 1 + z * z / n;
    var c = (p + z * z / (2 * n)) / d, m = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d;
    return [Math.max(0, c - m), Math.min(1, c + m)];
  }
  function field(rows, key, positive) {
    return rows.map(function (r) { return r[key]; }).filter(function (v) { return v != null && (!positive || v > 0); }).map(Number);
  }
  function dur(sec) {
    if (sec == null) return '—';
    if (sec < 90) return (sec < 10 ? Math.round(sec * 10) / 10 : Math.round(sec)) + ' ' + T('sec');
    return (Math.round(sec / 6) / 10) + ' ' + T('min');
  }
  function when(r) {
    var m = String(r.started_at || r.vacated_at || '').match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);
    if (m) return new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5]);
    return r.created_epoch ? new Date(r.created_epoch * 1000) : null;
  }
  function pad(n) { return (n < 10 ? '0' : '') + n; }

  /* ---------- selection ---------- */
  function windowStart(daysBack) {
    var d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - daysBack); return d;
  }
  function select() {
    var base = data.rows.filter(function (r) { return !view.table || r.table_id === view.table; });
    var days = { today: 1, d7: 7, d30: 30 }[view.range];
    if (!days) return { rows: base, previous: [] };
    var from = windowStart(days - 1), prevFrom = windowStart(days * 2 - 1);
    return {
      rows: base.filter(function (r) { return r.at && r.at >= from; }),
      // compare only when history covers the whole previous period
      previous: view.range === 'today' || !data.rows.some(function (r) { return r.at && r.at <= prevFrom; }) ? [] : base.filter(function (r) { return r.at && r.at >= prevFrom && r.at < from; })
    };
  }

  /* ---------- building blocks ---------- */
  function delta(now, before, nBefore, lowerIsBetter) {
    if (now == null || before == null || !before || nBefore < 5) return '';
    var pct = Math.round((now - before) / before * 100);
    var tone = !pct || lowerIsBetter == null ? '' : ((pct < 0) === lowerIsBetter ? ' good' : ' bad');
    return '<span class="an-delta' + tone + '">' + (pct > 0 ? '▲ ' : pct < 0 ? '▼ ' : '') + Math.abs(pct) + '% <em>' + esc(T('vs')) + '</em></span>';
  }
  function kpi(label, value, note, extra, n) {
    return '<div class="an-card an-kpi"><div class="an-label">' + esc(label) + '</div><div class="an-value">' + esc(value) + '</div>' +
      '<div class="an-note">' + esc(note) + '</div>' + (extra || '') +
      (n != null && n > 0 && n < 30 ? '<span class="an-flag">⚠ ' + esc(T('small')) + '</span>' : '') + '</div>';
  }
  function bars(items, markers) {
    var max = Math.max(1, Math.max.apply(null, items.map(function (i) { return i.value; })));
    var step = Math.ceil(items.length / 12);
    return '<div class="an-plot"><div class="an-ymax">' + max + '</div><div class="an-bars">' + items.map(function (i) {
      var tip = i.label + ': ' + i.value;
      return '<div class="an-col" tabindex="0" data-an-tip="' + esc(tip) + '" aria-label="' + esc(tip) + '">' +
        '<i style="height:' + (i.value ? Math.max(2, i.value / max * 100) : 0) + '%"></i></div>';
    }).join('') + (markers || []).map(function (m) {
      return '<span class="an-marker ' + m.cls + '" style="left:' + m.at + '%"><b>' + esc(m.text) + '</b></span>';
    }).join('') + '</div><div class="an-axis">' + items.map(function (i, x) {
      return '<span>' + (x % step ? '' : esc(i.tick)) + '</span>';
    }).join('') + '</div></div>';
  }
  function histogram(values, scale, unit, target) {
    if (!values.length) return '<div class="an-empty">' + esc(T('empty')) + '</div>';
    var v = values.map(function (x) { return x / scale; });
    var top = Math.max(quantile(v, 0.98), 1);
    var step = [0.5, 1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 1800, 3600].filter(function (s) { return top / s <= 11; })[0] || Math.ceil(top / 11);
    var count = Math.floor(top / step) + 1;
    var overflow = v.some(function (x) { return x >= count * step; });
    var bins = [];
    for (var i = 0; i < count; i++) bins.push({ value: 0, tick: String(i * step), label: i * step + '–' + (i + 1) * step + ' ' + unit });
    if (overflow) bins.push({ value: 0, tick: count * step + '+', label: '≥ ' + count * step + ' ' + unit });
    v.forEach(function (x) { bins[Math.min(bins.length - 1, Math.floor(x / step))].value++; });
    var span = bins.length * step, markers = [];
    var med = quantile(v, 0.5);
    markers.push({ cls: 'med', at: Math.min(100, med / span * 100), text: T('median') });
    if (target != null && target / scale <= count * step) markers.push({ cls: 'sla', at: target / scale / span * 100, text: T('target') });
    return bars(bins, markers) + '<div class="an-unit">' + esc(unit) + '</div>';
  }
  function heatmap(rows) {
    var grid = [], max = 0, hours = [];
    for (var d = 0; d < 7; d++) { grid.push(new Array(24).fill(0)); }
    rows.forEach(function (r) {
      if (!r.at) return;
      var day = (r.at.getDay() + 6) % 7, h = r.at.getHours();
      max = Math.max(max, ++grid[day][h]);
    });
    for (var i = 0; i < 24; i++) hours.push(i);
    var names = T('days').split(',');
    return '<div class="an-scroll"><div class="an-heat"><span></span>' + hours.map(function (h) { return '<small>' + (h % 3 ? '' : pad(h)) + '</small>'; }).join('') +
      grid.map(function (line, d) {
        return '<small>' + esc(names[d]) + '</small>' + line.map(function (c, h) {
          var tip = names[d] + ' ' + pad(h) + ':00: ' + c;
          return '<i tabindex="' + (c ? 0 : -1) + '" data-an-tip="' + esc(tip) + '" style="--a:' + (c ? (0.2 + 0.8 * c / max).toFixed(2) : 0) + '"></i>';
        }).join('');
      }).join('') + '</div></div><div class="an-legend">0 <span class="an-ramp"></span> ' + max + '</div>';
  }
  function tableStats(rows) {
    var groups = {};
    rows.forEach(function (r) { (groups[r.table_id] = groups[r.table_id] || []).push(r); });
    return Object.keys(groups).map(function (id) {
      var g = groups[id], greet = field(g, 'first_waiter_delay_sec');
      return {
        name: g[0].table_name || id, n: g.length, stay: quantile(field(g, 'dwell_duration_seconds', true), 0.5),
        greet: quantile(greet, 0.5), greetN: greet.length, reset: quantile(field(g, 'reset_delay_sec'), 0.5),
        sla: g.filter(function (r) { return !r.had_overdue_alert; }).length / g.length,
        guests: g.reduce(function (s, r) { return s + (r.max_guests || 0); }, 0) / g.length
      };
    }).sort(function (a, b) { return b.n - a.n || String(a.name).localeCompare(String(b.name)); });
  }
  function findings(rows, hours, greet, tables) {
    var out = [], n = rows.length;
    var peak = hours.indexOf(Math.max.apply(null, hours));
    if (hours[peak]) out.push(T('fPeak', { h: pad(peak) + ':00', c: hours[peak], n: n, p: Math.round(hours[peak] / n * 100) }));
    if (greet.length) {
      var ok = greet.filter(function (x) { return x <= data.threshold; }).length;
      out.push(T('fGreet', { p: Math.floor(ok / greet.length * 100), c: ok, n: greet.length, t: dur(data.threshold) }));
    }
    var slow = tables.filter(function (t) { return t.greetN >= 5; }).sort(function (a, b) { return b.greet - a.greet; });
    if (slow.length > 1) out.push(T('fSlow', { name: slow[0].name, v: dur(slow[0].greet), n: slow[0].greetN }));
    if (greet.length < n) out.push(T('fCover', { c: greet.length, n: n }));
    if (n < 30) out.push(T('fSmall'));
    return out;
  }
  function card(title, note, body, cls) {
    return '<section class="an-card ' + (cls || '') + '"><header><h4>' + esc(title) + '</h4><span>' + esc(note || '') + '</span></header>' + body + '</section>';
  }

  /* ---------- render ---------- */
  function render() {
    var sel = select(), rows = sel.rows, prev = sel.previous, n = rows.length;
    var body = $('an-body');
    $('an-csv').disabled = !n;
    if (!n) { body.innerHTML = '<div class="an-empty big">' + esc(T('empty')) + '</div>'; return; }
    var stay = field(rows, 'dwell_duration_seconds', true), greet = field(rows, 'first_waiter_delay_sec'), reset = field(rows, 'reset_delay_sec');
    var pStay = field(prev, 'dwell_duration_seconds', true), pGreet = field(prev, 'first_waiter_delay_sec'), pReset = field(prev, 'reset_delay_sec');
    var met = rows.filter(function (r) { return !r.had_overdue_alert; }).length, ci = wilson(met, n);
    var guests = rows.reduce(function (s, r) { return s + (r.max_guests || 0); }, 0);
    var note = function (v) { return T('p90') + ' ' + dur(quantile(v, 0.9)) + ' · ' + T('n') + ' = ' + v.length; };

    var kpis = kpi(T('visits'), n, guests + ' ' + T('guests'), delta(n, prev.length, prev.length, false), n) +
      kpi(T('stay'), dur(quantile(stay, 0.5)), note(stay), delta(quantile(stay, 0.5), quantile(pStay, 0.5), pStay.length, null), stay.length) +
      kpi(T('greet'), dur(quantile(greet, 0.5)), note(greet), delta(quantile(greet, 0.5), quantile(pGreet, 0.5), pGreet.length, true), greet.length) +
      kpi(T('reset'), dur(quantile(reset, 0.5)), note(reset), delta(quantile(reset, 0.5), quantile(pReset, 0.5), pReset.length, true), reset.length) +
      kpi(T('sla'), Math.round(met / n * 100) + '%', T('ci') + ' ' + Math.floor(ci[0] * 100) + '–' + Math.ceil(ci[1] * 100) + '%',
        '<div class="an-meter"><i style="width:' + (met / n * 100) + '%"></i></div>', n) +
      kpi(T('util'), data.summary.seat_utilization_pct != null ? data.summary.seat_utilization_pct + '%' : '—', T('utilNote'));

    var hours = new Array(24).fill(0), byDay = {};
    rows.forEach(function (r) {
      if (!r.at) return;
      hours[r.at.getHours()]++;
      var k = r.at.getFullYear() + '-' + pad(r.at.getMonth() + 1) + '-' + pad(r.at.getDate());
      byDay[k] = (byDay[k] || 0) + 1;
    });
    var days = Object.keys(byDay).sort().slice(-30);
    var tables = tableStats(rows);

    var tbl = '<div class="an-scroll"><table class="an-table"><thead><tr>' +
      [T('table'), T('visits'), T('avgGuests'), T('stay'), T('greet'), T('reset'), T('sla')].map(function (h) { return '<th>' + esc(h) + '</th>'; }).join('') +
      '</tr></thead><tbody>' + tables.map(function (t) {
        return '<tr><td>' + esc(t.name) + '</td><td><span class="an-inline"><i style="width:' + (t.n / tables[0].n * 100) + '%"></i></span>' + t.n + '</td><td>' + t.guests.toFixed(1) +
          '</td><td>' + esc(dur(t.stay)) + '</td><td>' + esc(dur(t.greet)) + '</td><td>' + esc(dur(t.reset)) + '</td><td>' + Math.round(t.sla * 100) + '%</td></tr>';
      }).join('') + '</tbody></table></div>';

    body.innerHTML = '<div class="an-kpis">' + kpis + '</div>' +
      card(T('findings'), '', '<ul class="an-findings">' + findings(rows, hours, greet, tables).map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>', 'an-insight') +
      '<div class="an-grid">' +
      card(T('hourly'), T('n') + ' = ' + n, bars(hours.map(function (c, h) { return { value: c, tick: pad(h), label: pad(h) + ':00' }; }))) +
      card(T('daily'), T('daysNote'), bars(days.map(function (k) { return { value: byDay[k], tick: k.slice(5), label: k }; }))) +
      card(T('greetDist'), T('n') + ' = ' + greet.length, histogram(greet, 1, T('sec'), data.threshold)) +
      card(T('stayDist'), T('n') + ' = ' + stay.length, histogram(stay, 60, T('min'))) +
      '</div>' + card(T('heat'), T('heatNote'), heatmap(rows)) + card(T('perTable'), T('median'), tbl) +
      '<p class="an-method">' + esc(T('method')) + '</p>';
  }

  function renderChrome() {
    $('an-title').textContent = T('title');
    $('an-sub').textContent = T('sub');
    $('an-range').innerHTML = ['today', 'd7', 'd30', 'all'].map(function (r) {
      return '<button type="button" class="lux-seg-btn' + (view.range === r ? ' active' : '') + '" aria-pressed="' + (view.range === r) + '" data-range="' + r + '">' + esc(T(r)) + '</button>';
    }).join('');
    var names = {};
    data.rows.forEach(function (r) { if (!names[r.table_id]) names[r.table_id] = r.table_name || r.table_id; });
    if (view.table && !names[view.table]) view.table = '';
    $('an-table-filter').innerHTML = '<option value="">' + esc(T('allTables')) + '</option>' + Object.keys(names).sort(function (a, b) {
      return String(names[a]).localeCompare(String(names[b]), undefined, { numeric: true });
    }).map(function (id) { return '<option value="' + esc(id) + '"' + (view.table === id ? ' selected' : '') + '>' + esc(names[id]) + '</option>'; }).join('');
    $('an-csv').textContent = T('csv');
    $('an-clear').textContent = T('clear');
    $('an-close').setAttribute('aria-label', T('close'));
  }

  function exportCsv() {
    var cols = ['table_name', 'station', 'camera_id', 'started_at', 'vacated_at', 'dwell_duration_seconds', 'max_guests', 'first_waiter_delay_sec', 'reset_delay_sec', 'had_overdue_alert'];
    var cell = function (v) {
      var s = v == null ? '' : String(v);
      if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // spreadsheet formula guard
      return '"' + s.replace(/"/g, '""') + '"';
    };
    var csv = [cols.join(',')].concat(select().rows.map(function (r) { return cols.map(function (c) { return cell(r[c]); }).join(','); })).join('\r\n');
    var a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }));
    a.download = 'visits_' + view.range + '.csv';
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }

  var request = 0;
  window.openAnalyticsModal = async function () {
    var mine = ++request;
    $('analytics-modal').classList.remove('hidden');
    renderChrome();
    $('an-body').innerHTML = '<div class="an-empty big">' + esc(T('loading')) + '</div>';
    $('an-csv').disabled = true;
    try {
      var get = async function (url) { var r = await fetch(url); if (!r.ok) throw new Error(r.status); return r.json(); };
      var res = await Promise.all([get('/api/analytics/sessions'), get('/api/analytics'), get('/api/settings').catch(function () { return {}; })]);
      if (mine !== request) return;
      data.rows = res[0].sessions.map(function (r) { r.at = when(r); return r; });
      data.summary = res[1];
      data.threshold = Number(res[2].alert_threshold_sec) || 90;
      renderChrome();
      render();
    } catch (e) {
      console.error('analytics', e);
      if (mine === request) $('an-body').innerHTML = '<div class="an-empty big">' + esc(T('error')) + '</div>';
    }
  };
  window.toggleAnalyticsModal = function (show) {
    $('analytics-modal').classList.toggle('hidden', !show);
    $('an-tip').hidden = true;
  };

  $('an-range').addEventListener('click', function (e) {
    var b = e.target.closest('[data-range]');
    if (!b) return;
    view.range = b.getAttribute('data-range');
    renderChrome(); render();
  });
  $('an-table-filter').addEventListener('change', function () { view.table = this.value; render(); });
  $('an-csv').addEventListener('click', exportCsv);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !$('analytics-modal').classList.contains('hidden')) window.toggleAnalyticsModal(false);
  });
  function tip(e) {
    var el = e.target.closest && e.target.closest('[data-an-tip]'), box = $('an-tip');
    if (!el) { box.hidden = true; return; }
    var r = el.getBoundingClientRect();
    box.textContent = el.getAttribute('data-an-tip');
    box.hidden = false;
    box.style.left = Math.max(8, Math.min(window.innerWidth - box.offsetWidth - 8, r.left + r.width / 2 - box.offsetWidth / 2)) + 'px';
    box.style.top = Math.max(8, r.top - box.offsetHeight - 6) + 'px';
  }
  ['mouseover', 'focusin', 'click'].forEach(function (ev) { $('analytics-modal').addEventListener(ev, tip); });
  $('an-body').addEventListener('scroll', function () { $('an-tip').hidden = true; });
})();
