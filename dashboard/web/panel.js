'use strict';
// Rack Panel. Renders /api/metrics on a 1280×400 faceplate and a desktop layout.
// Charts draw recorded samples only. A minute with no sample stays blank and is never interpolated.

const $ = (id) => document.getElementById(id);
const root = document.documentElement;
const n = (v) => typeof v === 'number' && Number.isFinite(v);
const f0 = new Intl.NumberFormat('en', {maximumFractionDigits: 0});
const f1 = new Intl.NumberFormat('en', {maximumFractionDigits: 1});
const clockFmt = new Intl.DateTimeFormat('en-GB', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const hmFmt = new Intl.DateTimeFormat('en-GB', {hour: '2-digit', minute: '2-digit'});
const RANK = {ok: 0, unconfigured: 0, unknown: 1, stale: 1, degraded: 2, offline: 3};
const worst = (...states) => states.reduce((a, b) => ((RANK[b] ?? 1) > (RANK[a] ?? 1) ? b : a), 'ok');
const desktop = matchMedia('(min-width: 1100px) and (min-height: 700px)');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
let palette = {};

// Writes skip unchanged content so a quiet panel does not restyle or relayout every second.
function put(id, value, fallback = '--') { const e = $(id), next = String(value ?? fallback); if (e.textContent !== next) e.textContent = next; }
function mark(id, state, label) { const e = $(id); if (e.dataset.state !== state) e.dataset.state = state; if (label !== undefined) put(id, label); }
function setData(el, key, value) { if (el.dataset[key] !== value) el.dataset[key] = value; }
const drawn = new Map();
// Rebuild a list only when its content changes.
function changed(id, key) { if (drawn.get(id) === key) return false; drawn.set(id, key); return true; }
// Doto's punctuation reads as a cross at display sizes, so separators use the label face.
function dots(id, value, fallback = '--') {
  const e = $(id);
  if (!changed(id, String(value ?? fallback))) return;
  e.textContent = '';
  for (const part of String(value ?? fallback).split(/([^0-9]+)/)) {
    if (!part) continue;
    if (/^[0-9]+$/.test(part)) e.append(part);
    else { const s = document.createElement('span'); s.className = 'pt'; s.textContent = part; e.append(s); }
  }
}

function duration(seconds) {
  if (!n(seconds)) return null;
  const m = Math.floor(seconds / 60), d = Math.floor(m / 1440), h = Math.floor(m / 60) % 24;
  if (d) return `${d}d ${h}h`;
  return h ? `${h}h ${m % 60}m` : `${m % 60}m`;
}

function ago(seconds) {
  if (!n(seconds)) return null;
  if (seconds < 5400) return `${Math.max(1, Math.round(seconds / 60))} min ago`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

function rate(bps) {
  if (!n(bps)) return {value: null, unit: 'kb/s', text: null};
  const [v, u] = bps >= 1e9 ? [bps / 1e9, 'gb/s'] : bps >= 1e6 ? [bps / 1e6, 'mb/s'] : bps >= 1e3 ? [bps / 1e3, 'kb/s'] : [bps, 'b/s'];
  const value = v >= 100 ? f0.format(v) : f1.format(v);
  return {value, unit: u, text: `${value} ${u}`};
}

const pct = (v) => (n(v) ? (v > 0 && v < 10 ? f1.format(v) : f0.format(v)) : null);
const tri = (v, yes, no, unknown = 'not reported') => (v === true ? ['ok', yes] : v === false ? ['degraded', no] : ['unknown', unknown]);

// One model for every view. Probe states come from the server; configuration facts can only lower them.
function derive(s) {
  const {host = {}, ethernet: eth = {}, smart, dns_log: log, probes = {}, backup = {}} = s;
  const adguard = probes.adguard || {state: 'unknown'};
  const unbound = probes.unbound || {state: 'unknown'};
  const tailscale = probes.tailscale || {state: 'unknown', label: 'Status unavailable'};
  const issues = [];
  const add = (state, title, detail = '') => issues.push({state, title, detail});

  let agState = adguard.state, agDetail = 'probe pending';
  if (adguard.state === 'offline') { agDetail = 'not answering on port 53'; add('offline', 'AdGuard is not answering', 'No reply to the local probe on port 53'); }
  else if (s.local_upstream === false) { agState = worst(agState, 'degraded'); agDetail = 'upstream is not local unbound'; add('degraded', 'AdGuard upstream changed', 'It no longer forwards only to local Unbound'); }
  else if (s.filtering === false) { agState = worst(agState, 'degraded'); agDetail = 'filtering is off'; add('degraded', 'AdGuard filtering is off', 'Protection or filtering is disabled'); }
  else if (adguard.state === 'degraded') { agDetail = adguard.signed === false ? 'signed reply not authenticated' : 'invalid reply not rejected'; add('degraded', 'AdGuard DNSSEC check failed', agDetail); }
  else if (adguard.state === 'ok') agDetail = s.local_upstream === true && s.filtering === true ? 'filtering, local upstream' : 'answering, config unverified';

  let ubState = unbound.state, ubDetail = 'probe pending';
  if (unbound.state === 'offline') { ubDetail = 'not answering on port 5335'; add('offline', 'Unbound is not answering', 'No reply to the local probe on port 5335'); }
  else if (s.recursive === false) { ubState = worst(ubState, 'degraded'); ubDetail = 'forward, stub or auth zone'; add('degraded', 'Unbound is not fully recursive', 'A forward, stub or auth zone is configured'); }
  else if (unbound.state === 'degraded') { ubDetail = unbound.signed === false ? 'signed reply not authenticated' : 'invalid reply not rejected'; add('degraded', 'Unbound DNSSEC check failed', ubDetail); }
  else if (unbound.state === 'ok') ubDetail = s.recursive === true ? 'recursive, dnssec verified' : 'validating, recursion unverified';

  const tests = [adguard.signed, unbound.signed, adguard.rejects_invalid, unbound.rejects_invalid];
  const dnssec = tests.every((v) => v === true) ? true : tests.includes(false) ? false : null;

  const temp = host.temp_c;
  const tempState = !n(temp) ? 'unknown' : temp >= 75 ? 'degraded' : 'ok';
  if (tempState === 'degraded') add('degraded', `SoC at ${f1.format(temp)} °C`, 'Above the 75 °C attention threshold');
  const mem = host.memory;
  const memState = !mem ? 'unknown' : mem.pct >= 90 ? 'degraded' : 'ok';
  if (memState === 'degraded') add('degraded', `Memory at ${pct(mem.pct)}%`, 'Above the 90% attention threshold');
  const disk = host.storage;
  const diskState = !disk ? 'unknown' : disk.pct >= 90 ? 'degraded' : 'ok';
  if (diskState === 'degraded') add('degraded', `Root filesystem at ${pct(disk.pct)}%`, 'Above the 90% attention threshold');

  const netState = eth.state || 'unknown';
  const netLabel = {ok: 'link and route', degraded: 'link, no default route', offline: 'no link'}[netState] || 'unknown';
  if (netState === 'offline') add('offline', 'Ethernet link is down', 'No carrier on the configured interface');
  if (netState === 'degraded') add('degraded', 'No default route', 'The link is up but there is no default route');

  const smartState = smart ? smart.state : s.facts_state === 'stale' ? 'stale' : 'unknown';
  if (smart && smart.state === 'degraded') add('degraded', 'NVMe SMART warning', 'Media errors, a critical warning or a failed self-assessment');
  if (tailscale.state === 'offline') add('offline', 'Tailscale disconnected', tailscale.label);
  if (tailscale.state === 'degraded') add('degraded', 'Tailscale node not online', tailscale.label);
  if (backup.state === 'degraded') add('degraded', 'Last backup failed', backup.at ? `Reported ${ago(Date.now() / 1000 - backup.at)}` : '');
  if (backup.state === 'stale') add('degraded', 'Backup is out of date', 'Last success is older than 36 hours');
  if (s.facts_state === 'stale') add('degraded', 'Disk and resolver facts are stale', 'The facts timer has not reported for over 95 s');

  const unknowns = [];
  if (s.facts_state === 'unknown') unknowns.push('disk and resolver facts');
  if (!n(host.cpu_pct)) unknowns.push('cpu');
  if (!n(temp)) unknowns.push('temperature');
  if (!mem || !disk) unknowns.push('memory or disk');
  if ([adguard.state, unbound.state].includes('unknown')) unknowns.push('resolver probes');
  if (tailscale.state === 'unknown') unknowns.push('tailscale');
  if (netState === 'unknown') unknowns.push('ethernet');
  if (backup.state === 'unknown') unknowns.push('backup status');
  if (s.facts_state === 'ok' && [s.recursive, s.local_upstream, s.filtering].some((v) => v == null)) unknowns.push('resolver configuration');

  issues.sort((a, b) => RANK[b.state] - RANK[a.state]);
  const overall = issues.length ? {state: worst(...issues.map((i) => i.state)), label: issues.length === 1 ? issues[0].title : `${issues.length} things need attention`}
    : unknowns.length ? {state: 'unknown', label: 'Telemetry incomplete'} : {state: 'ok', label: 'All checks passing'};
  const backupLabel = {ok: 'last success', degraded: 'failed', stale: 'out of date', unknown: 'status unreadable', unconfigured: 'not configured'}[backup.state] || 'unknown';
  const ms = (v) => (v === 0 ? '<1' : n(v) ? String(v) : null);

  const m = {
    hostname: s.hostname || 'rack', uptime: duration(host.uptime_s), overall, issues, unknowns,
    cpu: {pct: host.cpu_pct, text: pct(host.cpu_pct)},
    temp: {c: temp, text: n(temp) ? f1.format(temp) : null, state: tempState},
    memory: {pct: mem?.pct, text: pct(mem?.pct), used: mem ? mem.used_gib.toFixed(1) : null, total: mem ? mem.total_gib.toFixed(1) : null, state: memState},
    disk: {pct: disk?.pct, text: pct(disk?.pct), used: disk ? f0.format(disk.used_gib) : null, avail: disk ? f0.format(disk.available_gib) : null, total: disk ? f0.format(disk.total_gib) : null, state: diskState},
    smart: {state: smartState, temp: smart?.temp_c, wear: smart?.wear_pct, errors: smart?.media_errors,
      label: smart ? (smart.state === 'ok' ? 'smart passed' : 'smart warning') : smartState === 'stale' ? 'stale' : 'unavailable'},
    net: {state: netState, label: netLabel, rx: rate(eth.rx_bps), tx: rate(eth.tx_bps)},
    adguard: {state: agState, detail: agDetail, ms: ms(adguard.ms), signed: adguard.signed, rejects: adguard.rejects_invalid},
    unbound: {state: ubState, detail: ubDetail, ms: ms(unbound.ms), signed: unbound.signed, rejects: unbound.rejects_invalid},
    dns: {dnssec, recursive: s.recursive, filtering: s.filtering, localUpstream: s.local_upstream},
    log: log ? {requests: f0.format(log.requests) + (log.partial ? '+' : ''), blocked: f0.format(log.blocked) + (log.partial ? '+' : ''),
      share: log.requests ? Math.round(log.blocked * 100 / log.requests) : null, median: n(log.median_ms) ? f1.format(log.median_ms) : null} : null,
    tailscale, backup: {state: backup.state || 'unknown', label: backupLabel, when: backup.at ? ago(Date.now() / 1000 - backup.at) : null},
    facts: s.facts_state, history: s.history || null, artwork: s.artwork ?? null, settings: s.settings || {},
  };
  m.checks = [
    ['adguard home', agState, agDetail],
    ['unbound', ubState, ubDetail],
    ['dnssec tests', ...tri(dnssec, 'all four pass', 'a test failed', 'not yet tested')],
    ['recursion', ...tri(s.recursive, 'no forwards or stubs', 'forward, stub or auth zone')],
    ['adguard upstream', ...tri(s.local_upstream, 'local unbound only', 'not local unbound')],
    ['filtering', ...tri(s.filtering, 'enabled', 'disabled')],
    ['ethernet', netState, netLabel],
    ['tailscale', tailscale.state, tailscale.label.toLowerCase()],
    ['soc temperature', tempState, m.temp.text ? `${m.temp.text} °c, limit 75` : 'unknown'],
    ['memory', memState, m.memory.text ? `${m.memory.text}% used, limit 90` : 'unknown'],
    ['root filesystem', diskState, m.disk.text ? `${m.disk.text}% used, limit 90` : 'unknown'],
    ['nvme smart', smartState, n(m.smart.errors) ? `${m.smart.label}, ${m.smart.errors} media errors` : m.smart.label],
    ['facts timer', s.facts_state, {ok: 'reporting', stale: 'stale', unknown: 'not reporting'}[s.facts_state] || 'unknown'],
    ['backup', m.backup.state, m.backup.when ? `${m.backup.label}, ${m.backup.when}` : m.backup.label],
  ];
  const counted = m.checks.filter(([, state]) => state !== 'unconfigured');
  m.passing = counted.filter(([, state]) => state === 'ok').length;
  m.counted = counted.length;
  return m;
}

// History: group ten-second buckets into wall-clock columns. Empty columns stay null.
function columns(h, field, seconds, fn = 'avg') {
  const count = 3600 / seconds;
  const newest = Math.floor(h.end / seconds);
  const bins = Array.from({length: count}, () => []);
  const values = h[field] || [];
  values.forEach((v, i) => {
    if (v === null || v === undefined) return;
    const t = h.end - (values.length - 1 - i) * h.step;
    const index = count - 1 - (newest - Math.floor(t / seconds));
    if (index >= 0) bins[index].push(v);
  });
  return {newest: newest * seconds, values: bins.map((xs) => !xs.length ? null
    : fn === 'state' ? worst(...xs) : fn === 'max' ? Math.max(...xs) : xs.reduce((a, b) => a + b, 0) / xs.length)};
}

function coverage(h) {
  if (!h || !n(h.since)) return null;
  const minutes = Math.floor((h.end - h.since) / 60);
  return minutes >= 59 ? 'last 60 min' : `since ${hmFmt.format(new Date(h.since * 1000))}`;
}

// When a new column arrives, the history slides one column left. Values themselves never animate.
const motion = new WeakMap();
function slide(el, newest, seconds, draw) {
  let st = motion.get(el);
  if (!st) { motion.set(el, {newest, draw, raf: 0, start: 0}); draw(0); return; }
  st.draw = draw;
  if (newest !== st.newest) {
    const step = newest - st.newest === seconds && !reduced.matches && !document.hidden;
    st.newest = newest;
    if (step) {
      st.start = performance.now();
      if (!st.raf) {
        const frame = (now) => {
          const t = Math.min(1, (now - st.start) / 480);
          st.draw(1 - (1 - (1 - t) ** 3));
          st.raf = t < 1 ? requestAnimationFrame(frame) : 0;
        };
        st.raf = requestAnimationFrame(frame);
      }
      return;
    }
  }
  if (!st.raf) draw(0);
}

function pitch() { return Number(getComputedStyle(root).getPropertyValue('--pitch')) || 4; }

function surface(el, w, h) {
  const dpr = devicePixelRatio || 1;
  if (el.width !== Math.round(w * dpr) || el.height !== Math.round(h * dpr)) {
    el.width = Math.round(w * dpr); el.height = Math.round(h * dpr);
    el.style.width = `${w}px`; el.style.height = `${h}px`;
  }
  const ctx = el.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return ctx;
}

// Dot matrix: one column per bucket. A present near-zero value lights one dim dot.
function matrix(el, values, {min = 0, max = 1, rows = 10, warn = Infinity, mirror = null} = {}, offset = 0) {
  const p = pitch(), dot = p - 1, shift = offset * p;
  const ctx = surface(el, values.length * p, rows * p);
  const half = mirror ? rows / 2 : rows;
  const span = max - min || 1;
  values.forEach((v, i) => {
    const x = i * p + shift;
    const lower = mirror ? mirror[i] : null;
    if (!n(v) && !n(lower)) {
      ctx.fillStyle = palette.void;
      for (let r = 0; r < rows; r++) ctx.fillRect(x, r * p, dot, dot);
      return;
    }
    const draw = (value, flip) => {
      const lit = Math.round((Math.min(Math.max(value, min), max) - min) / span * half);
      for (let r = 0; r < half; r++) {
        ctx.fillStyle = r < lit ? (value >= warn ? palette.amber : palette.ink) : lit === 0 && r === 0 ? palette.ink3 : palette.off;
        ctx.fillRect(x, flip ? (half + r) * p : (half - 1 - r) * p, dot, dot);
      }
    };
    if (n(v)) draw(v, false); else for (let r = 0; r < half; r++) { ctx.fillStyle = palette.void; ctx.fillRect(x, (half - 1 - r) * p, dot, dot); }
    if (mirror) {
      if (n(lower)) draw(lower, true); else for (let r = 0; r < half; r++) { ctx.fillStyle = palette.void; ctx.fillRect(x, (half + r) * p, dot, dot); }
    }
  });
}

function ribbon(el, states, offset = 0, width = null) {
  const p = width ? width / states.length : pitch();
  const h = Math.max(8, Math.round(pitch() * 2.2));
  const ctx = surface(el, width || states.length * p, h);
  states.forEach((s, i) => {
    ctx.fillStyle = !s ? palette.void : s === 'ok' ? palette.ink4 : s === 'offline' ? palette.red : s === 'degraded' || s === 'stale' ? palette.amber : palette.off;
    ctx.fillRect(i * p + offset * p, 0, Math.max(1, p - 1), h);
  });
}

function bar(el, value, cells = 40) {
  const p = pitch() + 2, h = p * 4;
  const ctx = surface(el, cells * p, h);
  const lit = n(value) ? Math.max(value > 0 ? 1 : 0, Math.round(value / 100 * cells)) : 0;
  for (let i = 0; i < cells; i++) {
    ctx.fillStyle = i < lit ? (value >= 90 ? palette.amber : palette.ink) : palette.off;
    ctx.fillRect(i * p, 0, p - 2, h);
  }
}

// Continuous line chart for the detailed views. Gaps break the line.
function linePath(values, w, h, min, max) {
  const span = max - min || 1, step = w / (values.length - 1);
  let line = '', area = '', run = [];
  const flush = () => {
    if (run.length === 1) run.push([run[0][0] + 0.01, run[0][1]]);
    if (run.length) {
      const pts = run.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L');
      line += `M${pts}`;
      area += `M${run[0][0].toFixed(1)} ${h}L${pts}L${run[run.length - 1][0].toFixed(1)} ${h}Z`;
    }
    run = [];
  };
  values.forEach((v, i) => {
    if (!n(v)) { flush(); return; }
    run.push([i * step, h - (Math.min(Math.max(v, min), max) - min) / span * h]);
  });
  flush();
  return {line, area};
}

function chart(fig, series, {min, max, warn, unit, small}, newest, seconds) {
  const svg = fig.querySelector('svg');
  const w = svg.clientWidth, h = svg.clientHeight;
  if (!w || !h) return;
  const top = 4, inner = h - top - 1;
  const step = w / (series[0].values.length - 1);
  let built = false, plot = null;
  slide(svg, newest, seconds, (offset) => {
    if (!built) {
      svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
      let out = `<line class="rule" x1="0" x2="${w}" y1="${top}" y2="${top}"/><line class="rule" x1="0" x2="${w}" y1="${h - 0.5}" y2="${h - 0.5}"/>`;
      if (n(warn) && warn > min && warn < max) {
        const y = top + inner - (warn - min) / (max - min) * inner;
        out += `<line class="warn" x1="0" x2="${w}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
      }
      out += '<g class="plot">';
      series.forEach(({values, cls = ''}, i) => {
        const {line, area} = linePath(values, w, inner, min, max);
        if (i === 0 && area) out += `<path class="area" transform="translate(0 ${top})" d="${area}"/>`;
        out += `<path class="line ${cls}" transform="translate(0 ${top})" d="${line}"/>`;
      });
      out += `</g><text class="scale" x="${w - 2}" y="16" text-anchor="end">${f1.format(max)}${unit}</text>`;
      svg.innerHTML = out;
      plot = svg.querySelector('.plot');
      built = true;
    }
    plot.setAttribute('transform', `translate(${(offset * step).toFixed(1)} 0)`);
  });
  const [left, right] = small;
  const s = fig.querySelector('small');
  if (s) { s.textContent = ''; for (const t of [left, right]) { const span = document.createElement('span'); span.textContent = t; s.append(span); } }
}

// Views: soft keys, horizontal swipe and arrow keys. A #hash opens a view directly.
const keys = [...document.querySelectorAll('.keys button')];
const panes = [...document.querySelectorAll('.pane')];
const names = keys.map((b) => b.dataset.view);
function show(name) {
  if (!names.includes(name)) name = names[0];
  keys.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === name)));
  panes.forEach((p) => { p.hidden = p.dataset.view !== name; });
  root.dataset.view = name;
  if (model) paint(model);
}

// Ambient mode: artwork, clock and essentials. A fault always returns to the full panel.
let lastInput = Date.now(), swallow = false;
function ambient(on) { root.dataset.ambient = String(on); }
const inAmbient = () => root.dataset.ambient === 'true';

addEventListener('pointerdown', (e) => {
  lastInput = Date.now();
  if (inAmbient()) { e.preventDefault(); e.stopPropagation(); swallow = true; ambient(false); if (model) paint(model); }
}, true);
addEventListener('click', (e) => { if (swallow) { e.preventDefault(); e.stopPropagation(); swallow = false; } }, true);
addEventListener('keydown', (e) => {
  lastInput = Date.now();
  if (inAmbient()) { ambient(false); if (model) paint(model); return; }
  const i = names.indexOf(root.dataset.view);
  if (e.key === 'ArrowRight') show(names[Math.min(names.length - 1, i + 1)]);
  if (e.key === 'ArrowLeft') show(names[Math.max(0, i - 1)]);
});
$('window').addEventListener('click', () => ambient(true));
$('clock-key').addEventListener('click', () => ambient(true));
keys.forEach((b) => b.addEventListener('click', () => show(b.dataset.view)));
let swipe = null;
$('surface').addEventListener('pointerdown', (e) => { swipe = [e.clientX, e.clientY]; });
$('surface').addEventListener('pointerup', (e) => {
  if (!swipe || desktop.matches) return;
  const dx = e.clientX - swipe[0], dy = e.clientY - swipe[1];
  swipe = null;
  if (Math.abs(dx) < 70 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
  const i = names.indexOf(root.dataset.view);
  show(names[Math.min(names.length - 1, Math.max(0, i + (dx < 0 ? 1 : -1)))]);
});

// Artwork follows the server's token: absent hides the window, a new token reloads the image.
let artToken;
function artwork(token) {
  if (token === artToken) return;
  artToken = token;
  const img = $('art');
  if (!token) { img.removeAttribute('src'); root.dataset.art = 'none'; return; }
  img.onload = () => { root.dataset.art = 'on'; };
  img.onerror = () => { img.removeAttribute('src'); root.dataset.art = 'none'; };
  img.src = `/artwork?v=${token}`;
}

// Data paint: runs once per new sample or view change.
let latest = null, model = null, lastContact = null, attempted = false;
function paint(m) {
  model = m;
  if (document.title !== `${m.hostname} · Rack Panel`) document.title = `${m.hostname} · Rack Panel`;
  put('host', m.hostname);
  put('uptime', m.uptime ? `up ${m.uptime}` : '');
  artwork(m.artwork);

  dots('cpu', m.cpu.text); dots('temp', m.temp.text); dots('mem', m.memory.text);
  put('mem-sub', m.memory.total ? `of ${m.memory.total} gib` : 'capacity unknown');
  dots('rx', m.net.rx.value); put('rx-u', `${m.net.rx.unit} in`); put('tx', m.net.tx.text);
  mark('net-state', m.net.state, m.net.state === 'ok' ? 'link, route' : m.net.label);
  setData($('row-temp'), 'state', m.temp.state);
  setData($('row-mem'), 'state', m.memory.state);

  const nodes = [['ag', m.adguard], ['ub', m.unbound]];
  const rootState = m.unbound.state === 'offline' ? 'offline' : m.dns.recursive === true && m.unbound.state === 'ok' ? 'ok' : m.dns.recursive === false ? 'degraded' : 'unknown';
  for (const [k, r] of nodes) {
    setData($(`m-${k}`), 'state', r.state); dots(`m-${k}-ms`, r.ms); put(`m-${k}-why`, r.detail);
    setData($(`t-${k}`), 'state', r.state); dots(`t-${k}-ms`, r.ms); put(`t-${k}-why`, r.detail);
  }
  setData($('m-cl'), 'state', 'unknown');
  setData($('m-rt'), 'state', rootState); setData($('t-rt'), 'state', rootState);
  put('t-rt-why', m.dns.recursive === true ? 'recursive lookups' : m.dns.recursive === false ? 'forwarding configured' : 'recursion unverified');
  dots('q', m.log?.requests); dots('bl', m.log?.blocked);
  dots('q2', m.log?.requests); dots('bl2', m.log?.blocked); dots('med', m.log?.median);
  put('bl-share', m.log && m.log.share !== null ? `filtered, ${m.log.share}%` : 'filtered');
  const yn = (v) => (v === true ? ['ok', 'yes'] : v === false ? ['offline', 'no'] : ['unknown', '--']);
  mark('r-ag-s', ...yn(m.adguard.signed)); mark('r-ub-s', ...yn(m.unbound.signed));
  mark('r-ag-r', ...yn(m.adguard.rejects)); mark('r-ub-r', ...yn(m.unbound.rejects));
  dots('lat', m.adguard.ms ? `${m.adguard.ms} ms` : null);

  dots('disk', m.disk.text);
  bar($('bar-disk'), m.disk.pct);
  put('disk-sub', m.disk.total ? `${m.disk.used} of ${m.disk.total} gib used, ${m.disk.avail} free` : 'capacity unknown');
  mark('smart', m.smart.state, n(m.smart.errors) ? `${m.smart.label}, ${m.smart.errors} errors` : m.smart.label);
  put('smart-t', n(m.smart.temp) ? `${m.smart.temp} °c, ${n(m.smart.wear) ? m.smart.wear : '?'}% wear` : null);
  put('uptime2', m.uptime);
  dots('c-cpu-v', m.cpu.text ? `${m.cpu.text}%` : null);
  dots('c-temp-v', m.temp.text ? `${m.temp.text} °c` : null);
  dots('c-mem-v', m.memory.used ? `${m.memory.used} gib` : null);
  dots('c-net-v', m.net.rx.text);
  setData($('c-temp'), 'state', m.temp.state);
  setData($('c-mem'), 'state', m.memory.state);

  dots('pass', String(m.passing));
  put('pass-of', `of ${m.counted} checks passing`);
  if (changed('checklist', JSON.stringify(m.checks))) {
    const list = $('checklist');
    list.textContent = '';
    for (const [name, state, detail] of m.checks) {
      const li = document.createElement('li');
      li.dataset.state = state;
      const strong = document.createElement('strong'); strong.textContent = name;
      const span = document.createElement('span'); span.textContent = detail;
      li.append(document.createElement('i'), strong, span);
      list.append(li);
    }
  }
  const count = $('key-count');
  put('key-count', m.issues.length || '', '');
  setData(count, 'state', m.overall.state);
  dots('a-temp', m.temp.text); dots('a-dns', m.adguard.ms); put('a-pass', `${m.passing}/${m.counted}`);

  history(m);
  status();
}

function history(m) {
  const h = m.history;
  const span = coverage(h);
  put('axis-window', span ? `${span}, per minute` : 'collecting history');
  put('ribbon-label', span ? `dns health, ${span}` : 'dns health, collecting');
  if (!h) return;
  const big = desktop.matches;
  const per = (field, fn) => columns(h, field, 60, fn);
  const cpu = per('cpu'), temp = per('temp', 'max'), mem = per('mem'), rx = per('rx', 'max'), tx = per('tx', 'max');
  const t = cpu.newest;
  slide($('mx-cpu'), t, 60, (o) => matrix($('mx-cpu'), cpu.values, {max: 100, warn: 95}, o));
  slide($('mx-temp'), t, 60, (o) => matrix($('mx-temp'), temp.values, {min: 20, max: 90, warn: 75}, o));
  slide($('mx-mem'), t, 60, (o) => matrix($('mx-mem'), mem.values, {max: 100, warn: 90}, o));
  const peak = Math.max(1000, ...rx.values.filter(n), ...tx.values.filter(n));
  slide($('mx-net'), t, 60, (o) => matrix($('mx-net'), rx.values, {max: peak, mirror: tx.values}, o));
  const dns = per('dns', 'state');
  slide($('ribbon'), t, 60, (o) => ribbon($('ribbon'), dns.values, o));

  const fine = (field, fn) => columns(h, field, 30, fn);
  const visible = (id) => $(id).getBoundingClientRect().width > 0;
  if (visible('c-lat') || big) {
    const lat = fine('dns_ms', 'max');
    const hi = Math.max(10, ...lat.values.filter(n));
    chart($('c-lat'), [{values: lat.values}], {min: 0, max: hi, unit: ' ms', small: [span || 'collecting history', 'now']}, lat.newest, 30);
    const states = fine('dns', 'state');
    const width = $('c-lat').clientWidth;
    if (width) slide($('ribbon2'), states.newest, 30, (o) => ribbon($('ribbon2'), states.values, o, width));
  }
  if (visible('c-cpu') || big) {
    const c = fine('cpu'), te = fine('temp', 'max'), me = fine('mem'), r = fine('rx', 'max'), x = fine('tx', 'max');
    const cHi = Math.max(10, ...c.values.filter(n));
    chart($('c-cpu'), [{values: c.values}], {min: 0, max: Math.min(100, Math.ceil(cHi / 10) * 10), warn: 95, unit: '%', small: [span || '', 'mean per 30 s']}, c.newest, 30);
    const tv = te.values.filter(n);
    const tLo = tv.length ? Math.floor(Math.min(...tv) - 2) : 30, tHi = tv.length ? Math.ceil(Math.max(...tv) + 2) : 80;
    chart($('c-temp'), [{values: te.values}], {min: tLo, max: Math.max(tHi, tLo + 6), warn: 75, unit: ' °c', small: [`low ${tLo} °c`, 'peak per 30 s']}, te.newest, 30);
    const mHi = Math.min(100, Math.max(20, Math.ceil(Math.max(0, ...me.values.filter(n)) / 10) * 10 + 10));
    chart($('c-mem'), [{values: me.values}], {min: 0, max: mHi, warn: 90, unit: '%', small: [m.memory.text ? `${m.memory.text}% of ${m.memory.total} gib` : '', 'mean per 30 s']}, me.newest, 30);
    const nHi = Math.max(1000, ...r.values.filter(n), ...x.values.filter(n));
    const k = rate(nHi);
    chart($('c-net'), [{values: r.values}, {values: x.values, cls: 'second'}], {min: 0, max: nHi, unit: '', small: ['in, solid', 'out, dashed']}, r.newest, 30);
    $('c-net').querySelector('.scale').textContent = k.text;
  }
}

// Status: runs every second so freshness is always current.
function status(meta = currentMeta()) {
  put('clock', meta.clock);
  dots('a-clock', meta.clock.slice(0, 5));
  const m = model;
  const issues = m ? [...m.issues] : [];
  if (meta.mode === 'stale') issues.unshift({state: 'stale', title: 'Telemetry is stale', detail: `Last sample ${meta.refreshed}`});
  if (meta.mode === 'offline' && m) issues.unshift({state: 'offline', title: 'Panel server unreachable', detail: `Showing data from ${meta.refreshed}`});
  put('fresh', {stale: 'stale', offline: m ? 'unreachable' : ''}[meta.mode] || '', '');

  let state, label;
  if (!m) [state, label] = meta.mode === 'offline' ? ['offline', 'dashboard unreachable'] : ['unknown', 'waiting for telemetry'];
  else if (meta.mode === 'live') [state, label] = [m.overall.state, m.overall.label.toLowerCase()];
  else [state, label] = [issues[0].state, issues[0].title.toLowerCase()];
  mark('status', state, label);
  mark('a-status', state, label);

  const alert = issues.some((i) => i.state === 'degraded' || i.state === 'offline' || i.state === 'stale');
  setData(root, 'alert', String(alert));
  if (alert && inAmbient()) ambient(false);
  const minutes = m?.settings?.ambient_minutes;
  if (!alert && m && meta.mode === 'live' && n(minutes) && !inAmbient() && Date.now() - lastInput > minutes * 60000) ambient(true);

  if (!m) { put('tally', '', ''); return; }
  const note = m.unknowns.length ? 'some readings missing' : m.backup.state === 'unconfigured' ? 'backup not configured' : '';
  put('tally', `${m.passing} of ${m.counted} checks passing${note ? `, ${note}` : ''}`);
  const list = $('issues');
  if (!changed('issues', JSON.stringify(issues))) return;
  list.textContent = '';
  // One problem is already named by the status line, so only its detail is added. Three or more show titles only.
  list.dataset.compact = String(issues.length > 2);
  const shown = issues.slice(0, 3);
  for (const issue of shown) {
    const li = document.createElement('li');
    li.dataset.state = issue.state;
    if (issues.length > 1) { const strong = document.createElement('strong'); strong.textContent = issue.title.toLowerCase(); li.append(strong); }
    if (issue.detail) { const span = document.createElement('span'); span.textContent = issue.detail.toLowerCase(); li.append(span); }
    list.append(li);
  }
  if (issues.length > 3) {
    const li = document.createElement('li');
    li.dataset.state = 'unknown';
    li.textContent = `${issues.length - 3} more in checks`;
    list.append(li);
  }
}

// Polling and freshness, matching the panel's established rules.
function currentMeta() {
  const age = latest ? Date.now() - latest.at * 1000 : null;
  const fresh = latest && age >= -5000 && age < 18000;
  const reachable = lastContact && Date.now() - lastContact < 18000;
  let mode = 'live';
  if (!latest) mode = attempted ? 'offline' : 'waiting';
  else if (!fresh || !reachable) mode = reachable ? 'stale' : 'offline';
  setData(root, 'mode', mode);
  return {mode, clock: clockFmt.format(new Date()), refreshed: latest ? clockFmt.format(new Date(latest.at * 1000)) : null};
}

async function refresh() {
  try {
    const response = await fetch('/api/metrics', {signal: AbortSignal.timeout(4500)});
    if (!response.ok) throw new Error('unavailable');
    const snapshot = await response.json();
    if (!n(snapshot.at)) throw new Error('no sample time');
    latest = snapshot;
    lastContact = Date.now();
    paint(derive(snapshot));
  } catch {
    status();
  } finally {
    attempted = true;
    setTimeout(refresh, 3000);
  }
}

function readPalette() {
  const css = getComputedStyle(root);
  const v = (name) => css.getPropertyValue(name).trim();
  palette = {ink: v('--ink'), ink3: v('--ink-3'), ink4: v('--ink-4'), off: v('--off'), void: v('--void'), amber: v('--amber'), red: v('--red')};
}

function blank() {
  const empty = (count) => Array(count).fill(null);
  for (const id of ['mx-cpu', 'mx-temp', 'mx-mem', 'mx-net']) matrix($(id), empty(60));
  ribbon($('ribbon'), empty(60));
  bar($('bar-disk'), null);
}

readPalette();
blank();
// Redraw charts when their boxes change size, such as after fonts load or a view opens.
let resizeQueued = false;
const resized = new ResizeObserver(() => {
  if (resizeQueued || !model) return;
  resizeQueued = true;
  requestAnimationFrame(() => { resizeQueued = false; history(model); });
});
document.querySelectorAll('.chart svg').forEach((svg) => resized.observe(svg));
desktop.addEventListener('change', () => { readPalette(); blank(); if (latest) paint(model); });
show(location.hash.slice(1));
status();
setInterval(() => status(), 1000);
refresh();
