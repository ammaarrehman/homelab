'use strict';

const el = (id) => document.getElementById(id);
const n = (value) => typeof value === 'number' && Number.isFinite(value);
const number = new Intl.NumberFormat(undefined, {maximumFractionDigits: 1});
const displayTime = new Intl.DateTimeFormat(undefined, {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const labels = {ok: 'Online', degraded: 'Degraded', offline: 'Offline', unknown: 'Unknown',
  stale: 'Stale', unconfigured: 'Unconfigured'};
let latest = null;
let lastContact = null;

function text(id, value) { el(id).textContent = value; }

function state(id, status, label = labels[status]) {
  el(id).dataset.state = status;
  text(id, label);
}

function percent(id, value, warn) {
  text(id, n(value) ? `${Math.round(value)}%` : '—');
  const meter = el(`${id}-meter`);
  meter.hidden = !n(value);
  if (n(value)) {
    meter.value = value;
    meter.dataset.state = value >= warn ? 'degraded' : 'ok';
  }
}

function rate(bps) {
  if (!n(bps)) return '—';
  if (bps >= 1e6) return `${number.format(bps / 1e6)} Mb/s`;
  return `${number.format(bps / 1e3)} kb/s`;
}

function uptime(seconds) {
  if (!n(seconds)) return '—';
  const minutes = Math.floor(seconds / 60);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor(minutes / 60) % 24;
  return days ? `${days}d ${hours}h` : `${hours}h ${minutes % 60}m`;
}

function checks(snapshot) {
  const {adguard, unbound, tailscale} = snapshot.probes;
  const values = [adguard.state, unbound.state, tailscale.state, snapshot.ethernet.state,
    snapshot.facts_state, snapshot.smart?.state ?? 'unknown', snapshot.backup.state];
  if (snapshot.recursive === false || snapshot.local_upstream === false || snapshot.filtering === false ||
      snapshot.host.temp_c >= 75 || snapshot.host.memory?.pct >= 90 || snapshot.host.storage?.pct >= 90 ||
      values.some((value) => value === 'offline' || value === 'degraded')) {
    return ['degraded', 'Attention needed'];
  }
  if (values.some((value) => value === 'unknown' || value === 'stale') ||
      [snapshot.recursive, snapshot.local_upstream, snapshot.filtering].some((value) => value == null) ||
      !n(snapshot.host.cpu_pct) || !n(snapshot.host.temp_c) || !snapshot.host.memory || !snapshot.host.storage) {
    return ['unknown', 'Telemetry incomplete'];
  }
  return ['ok', 'Services online'];
}

function render(snapshot) {
  const {host, ethernet, smart, dns_log: log, probes, backup} = snapshot;
  const {adguard, unbound, tailscale} = probes;
  const adguardState = adguard.state === 'ok' && (snapshot.local_upstream === false || snapshot.filtering === false)
    ? 'degraded' : adguard.state;
  const unboundState = unbound.state === 'ok' && snapshot.recursive === false ? 'degraded' : unbound.state;

  text('hostname', snapshot.hostname);
  text('uptime', uptime(host.uptime_s));
  percent('cpu', host.cpu_pct, 95);
  percent('memory', host.memory?.pct, 90);
  percent('storage', host.storage?.pct, 90);
  text('cpu-temp', n(host.temp_c) ? `${number.format(host.temp_c)} °C SoC` : 'Temperature unknown');
  text('mem-sub', host.memory ? `${number.format(host.memory.used_gib)} / ${number.format(host.memory.total_gib)} GiB` : 'Capacity unknown');
  text('disk-sub', smart ? `SMART ${smart.state === 'ok' ? 'passed' : 'warning'}` :
    `SMART ${snapshot.facts_state === 'stale' ? 'stale' : 'unknown'}`);
  state('ethernet', ethernet.state, ethernet.state === 'ok' ? 'Link and route' : labels[ethernet.state]);
  text('rx', rate(ethernet.rx_bps));
  text('tx', rate(ethernet.tx_bps));

  state('adguard', adguardState);
  state('unbound', unboundState);
  text('adguard-desc', snapshot.local_upstream === true && snapshot.filtering === true ? 'Filtering · local upstream' :
    snapshot.local_upstream === false ? 'Local upstream mismatch' : snapshot.filtering === false ? 'Filtering inactive' : 'Upstream or filter status unknown');
  text('unbound-desc', snapshot.recursive === true && unboundState === 'ok' ? 'Recursive · DNSSEC verified' :
    snapshot.recursive === false ? 'Forward, stub or auth zone present' : 'Recursion or validation unverified');
  text('queries', log ? `${number.format(log.requests)}${log.partial ? '+' : ''}` : '—');
  text('blocked', log ? `${number.format(log.blocked)}${log.partial ? '+' : ''}` : '—');
  text('latency', adguard.ms === 0 ? '<1 ms' : n(adguard.ms) ? `${adguard.ms} ms` : '—');
  state('tail', tailscale.state);
  state('backup', backup.state);
  text('detail-disk', host.storage ? `${number.format(host.storage.available_gib)} GiB available of ${number.format(host.storage.total_gib)} GiB` : 'Unknown');
  text('detail-smart', smart
    ? `SMART ${smart.state === 'ok' ? 'passed' : 'warning'} · ${n(smart.temp_c) ? `${smart.temp_c} °C` : 'temp unknown'} · ${n(smart.media_errors) ? `${smart.media_errors} media errors` : 'error count unknown'}`
    : 'SMART data unavailable');
  text('detail-backup', backup.at ? `${labels[backup.state]} · ${new Date(backup.at * 1000).toLocaleString()}` : labels[backup.state]);
  text('detail-tail', tailscale.label);
  text('detail-dnssec', adguard.signed && unbound.signed && adguard.rejects_invalid && unbound.rejects_invalid
    ? 'Signed reply authenticated · invalid reply rejected' : 'Validation incomplete');
  text('detail-log', log ? `${log.partial ? 'Partial history' : 'Persisted queries'} · ${n(log.median_ms) ? `${number.format(log.median_ms)} ms median` : 'latency unavailable'}` : 'Aggregate unavailable');
}

function freshness() {
  const age = latest && Date.now() - latest.at * 1000;
  const fresh = latest && age >= -5000 && age < 18000;
  const reachable = lastContact && Date.now() - lastContact < 18000;
  document.body.dataset.stale = String(Boolean(latest && (!fresh || !reachable)));
  if (latest) {
    text('updated', `Refreshed ${displayTime.format(new Date(latest.at * 1000))}`);
    if (fresh && reachable) state('overall', ...checks(latest));
    else state('overall', reachable ? 'stale' : 'offline', reachable ? 'Telemetry stale' : 'Offline · showing stale data');
  } else if (!reachable) {
    state('overall', 'offline', 'Dashboard unreachable');
  }
}

async function refresh() {
  try {
    const response = await fetch('/api/metrics', {signal: AbortSignal.timeout(4500)});
    if (!response.ok) throw new Error('Telemetry unavailable');
    const snapshot = await response.json();
    if (!n(snapshot.at)) throw new Error('Missing sample time');
    render(snapshot);
    latest = snapshot;
    lastContact = Date.now();
  } catch {
    if (!latest) state('overall', 'unknown', 'Waiting for telemetry');
  } finally {
    freshness();
    setTimeout(refresh, 3000);
  }
}

for (const button of document.querySelectorAll('nav button')) {
  button.addEventListener('click', () => {
    for (const item of document.querySelectorAll('nav button')) {
      const active = item === button;
      item.setAttribute('aria-pressed', String(active));
      el(item.getAttribute('aria-controls')).hidden = !active;
    }
  });
}

refresh();
