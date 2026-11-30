#!/usr/bin/env python3
"""Collect read-only rack telemetry and serve a loopback-only dashboard."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import statistics
import subprocess
import threading
import time

PORT = 8743
DETAILS = Path('/run/rack-panel-facts/facts.json')
STATIC_DIR = Path(__file__).resolve().parent / 'web'
MIB = 1024 ** 2
GIB = 1024 ** 3
STEP = 10
SLOTS = 360
ARTWORK = Path('/var/lib/rack-panel/artwork')
ART_LIMIT = 8 * MIB
RANK = {'ok': 0, 'unknown': 1, 'stale': 1, 'degraded': 2, 'offline': 3}
STATIC = (
    ('/', 'index.html', 'text/html; charset=utf-8'),
    ('/panel.css', 'panel.css', 'text/css; charset=utf-8'),
    ('/panel.js', 'panel.js', 'text/javascript; charset=utf-8'),
    ('/fonts/doto.woff2', 'fonts/doto.woff2', 'font/woff2'),
    ('/fonts/martian-mono.woff2', 'fonts/martian-mono.woff2', 'font/woff2'),
)
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
       "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")


def json_file(path):
    with path.open('rb') as source:
        return json.loads(source.read(65537))


def attempt(read):
    try:
        return read()
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def command(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=4,
                                env={**os.environ, 'LC_ALL': 'C'})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def cpu_ticks():
    values = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    return sum(values), values[3] + values[4]


def memory():
    values = {key: int(value.split()[0]) for key, value in
              (line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())}
    total = values['MemTotal']
    used = total - values['MemAvailable']
    return {'used_gib': used / MIB, 'total_gib': total / MIB, 'pct': used * 100 / total}


def storage():
    stat = os.statvfs('/')
    total = stat.f_blocks * stat.f_frsize
    return {'used_gib': (stat.f_blocks - stat.f_bfree) * stat.f_frsize / GIB,
            'available_gib': stat.f_bavail * stat.f_frsize / GIB,
            'total_gib': total / GIB, 'pct': (stat.f_blocks - stat.f_bfree) * 100 / stat.f_blocks}


def ethernet(interface):
    root = Path('/sys/class/net') / interface
    carrier = int((root / 'carrier').read_text())
    rows = Path('/proc/net/route').read_text().splitlines()[1:]
    default_route = any(r[0] == interface and r[1] == '00000000' and int(r[3], 16) & 1
                        for r in (line.split() for line in rows) if len(r) > 3)
    return (carrier, default_route, int((root / 'statistics/rx_bytes').read_text()),
            int((root / 'statistics/tx_bytes').read_text()))


def dig(port, name):
    out = command('/usr/bin/dig', '@127.0.0.1', '-p', str(port), name, 'A', '+dnssec',
                  '+time=2', '+tries=1', '+noall', '+comments', '+stats')
    if out is None:
        return None
    status = re.search(r'\bstatus: (\w+)', out)
    flags = re.search(r'\bflags: ([^;]*)', out)
    duration = re.search(r'Query time: (\d+) msec', out)
    if not status or not flags:
        return None
    return {'status': status[1], 'authentic': 'ad' in flags[1].split(),
            'ms': int(duration[1]) if duration else None}


def resolver(port):
    signed = dig(port, 'cloudflare.com')
    if signed is None:
        return {'state': 'offline', 'signed': None, 'rejects_invalid': None, 'ms': None}
    invalid = dig(port, 'dnssec-failed.org')
    authentic = signed['status'] == 'NOERROR' and signed['authentic']
    rejects_invalid = invalid['status'] == 'SERVFAIL' if invalid else None
    return {'state': 'ok' if authentic and rejects_invalid else 'degraded',
            'signed': authentic, 'rejects_invalid': rejects_invalid, 'ms': signed['ms']}


def tailscale():
    executable = shutil.which('tailscale')
    response = command(executable, 'status', '--json') if executable else None
    info = attempt(lambda: json.loads(response)) if response else None
    if not info or not info.get('BackendState'):
        return {'state': 'unknown', 'label': 'Status unavailable'}
    state = info['BackendState']
    if state == 'Running' and info.get('Self', {}).get('Online') is True:
        return {'state': 'ok', 'label': 'Node online'}
    if state in ('Stopped', 'NeedsLogin'):
        return {'state': 'offline', 'label': 'Disconnected'}
    return {'state': 'degraded', 'label': 'Node is not online'}


def backup(path):
    if not path:
        return {'state': 'unconfigured', 'at': None}
    doc = attempt(lambda: json_file(Path(path)))
    if not isinstance(doc, dict):
        return {'state': 'unknown', 'at': None}
    at = doc.get('at')
    if not isinstance(at, (int, float)) or not 0 <= time.time() - at:
        return {'state': 'unknown', 'at': None}
    if doc.get('result') == 'failed':
        return {'state': 'degraded', 'at': at}
    if doc.get('result') != 'success':
        return {'state': 'unknown', 'at': None}
    return {'state': 'stale' if time.time() - at > 36 * 3600 else 'ok', 'at': at}


def stats_from_log(paths, now=None, limit=2 * MIB):
    """Project records to windowed counts and median latency, discarding names and clients."""
    now = time.time() if now is None else now
    cutoff = now - 3600
    durations = []
    requests = blocked = 0
    newest = None
    partial = False
    for path in paths:
        try:
            with path.open('rb') as source:
                stat = os.fstat(source.fileno())
                if stat.st_mtime < cutoff:
                    continue
                offset = max(stat.st_size - limit, 0)
                first_time = None
                source.seek(offset)
                if offset:
                    source.readline()
                for line in source:
                    row = attempt(lambda: json.loads(line))
                    if not isinstance(row, dict) or not isinstance(row.get('T'), str):
                        partial = True
                        continue
                    try:
                        timestamp = datetime.fromisoformat(row['T'])
                        if timestamp.tzinfo is None:
                            raise ValueError('query log timestamp has no timezone')
                        at = timestamp.timestamp()
                    except (ValueError, OverflowError, OSError):
                        partial = True
                        continue
                    if first_time is None:
                        first_time = at
                    if not cutoff <= at <= now:
                        continue
                    if row.get('IP') == '127.0.0.1' and str(row.get('QH', '')).rstrip('.').lower() in (
                            'cloudflare.com', 'dnssec-failed.org'):
                        continue
                    result = row.get('Result')
                    if not isinstance(result, dict):
                        partial = True
                        continue
                    requests += 1
                    newest = at if newest is None else max(newest, at)
                    blocked += result.get('IsFiltered') is True or result.get('isFiltered') is True
                    duration = row.get('Elapsed')
                    if type(duration) is int and duration >= 0:
                        durations.append(duration / 1_000_000)
                if offset and (first_time is None or first_time > cutoff):
                    partial = True
        except FileNotFoundError:
            if path == paths[0]:
                return None
        except OSError:
            return None
    return {'requests': requests, 'blocked': blocked, 'partial': partial,
            'median_ms': statistics.median(durations) if durations else None, 'newest': newest}


def smart():
    try:
        result = subprocess.run(('/usr/sbin/smartctl', '-H', '-A', '-j', '/dev/nvme0'),
                                capture_output=True, text=True, timeout=4)
        doc = json.loads(result.stdout)
        if result.returncode & 7 or type(doc.get('smart_status', {}).get('passed')) is not bool:
            return None
        health = doc.get('nvme_smart_health_information_log', {})
        warning = health.get('critical_warning')
        errors = health.get('media_errors')
        passed = doc['smart_status']['passed']
        if type(warning) is not int or type(errors) is not int:
            return None
        return {'state': 'degraded' if not passed or warning or errors else 'ok',
                'temp_c': doc.get('temperature', {}).get('current'),
                'wear_pct': health.get('percentage_used'), 'media_errors': errors}
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return None


def facts(agh_dir):
    # YAML is decoded only by the local timer. The HTTP process never reads this file.
    import yaml
    try:
        config = yaml.safe_load((agh_dir / 'AdGuardHome.yaml').read_text())
    except (OSError, yaml.YAMLError):
        config = None
    local = filtered = None
    logged = None
    if isinstance(config, dict):
        dns = config.get('dns') or {}
        clients = (config.get('clients') or {}).get('persistent') or []
        local = (dns.get('upstream_dns') == ['127.0.0.1:5335'] and
                 not dns.get('upstream_dns_file') and not dns.get('fallback_dns') and
                 not any(client.get('upstreams') for client in clients))
        filtering = config.get('filtering') or {}
        filtered = filtering.get('filtering_enabled') is True and filtering.get('protection_enabled') is True
        querylog = config.get('querylog') or {}
        if querylog.get('enabled') and querylog.get('file_enabled'):
            data = agh_dir / 'data'
            logged = stats_from_log((data / 'querylog.json', data / 'querylog.json.1'))
    forwards = command('/usr/sbin/unbound-control', 'list_forwards')
    stubs = command('/usr/sbin/unbound-control', 'list_stubs')
    auth = command('/usr/sbin/unbound-control', 'list_auth_zones')
    recursive = None
    if None not in (forwards, stubs, auth):
        roots = all(row.split()[0] == '.' for row in stubs.splitlines() if row.strip())
        recursive = not forwards.strip() and not auth.strip() and roots
    return {'at': time.time(), 'smart': smart(), 'recursive': recursive,
            'local_upstream': local, 'filtering': filtered, 'dns_log': logged}


def write_facts(path, agh_dir):
    data = facts(agh_dir)
    temp = path.with_suffix('.tmp')
    with temp.open('w') as output:
        json.dump(data, output, allow_nan=False)
    temp.chmod(0o644)
    temp.replace(path)


def worst(*states):
    return max(states, key=lambda state: RANK.get(state, 1))


class History:
    """One hour of ten-second buckets, held in memory only.

    A bucket that received no sample stays null. Nothing is interpolated and nothing is
    written to disk, so a restart begins a new history.
    """
    AVERAGE = ('cpu', 'mem', 'rx', 'tx')
    PEAK = ('temp', 'dns_ms')

    def __init__(self):
        self.lock = threading.Lock()
        self.buckets = {}

    def add(self, at, values, dns=None):
        key = int(at // STEP) * STEP
        with self.lock:
            for old in [k for k in self.buckets if not key - (SLOTS - 1) * STEP <= k <= key]:
                del self.buckets[old]
            bucket = self.buckets.setdefault(key, {'sum': {}, 'count': {}, 'peak': {}, 'dns': None})
            for name, value in values.items():
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                    continue
                if name in self.AVERAGE:
                    bucket['sum'][name] = bucket['sum'].get(name, 0) + value
                    bucket['count'][name] = bucket['count'].get(name, 0) + 1
                elif name in self.PEAK:
                    bucket['peak'][name] = max(value, bucket['peak'].get(name, value))
            if dns:
                bucket['dns'] = dns if bucket['dns'] is None else worst(bucket['dns'], dns)

    def export(self, now):
        """Columnar arrays, oldest first. The last slot is the bucket still in progress."""
        end = int(now // STEP) * STEP
        start = end - (SLOTS - 1) * STEP
        with self.lock:
            rows = [self.buckets.get(start + index * STEP) for index in range(SLOTS)]
        out = {'step': STEP, 'end': end, 'since': None}
        for name in self.AVERAGE + self.PEAK + ('dns',):
            out[name] = []
        for index, row in enumerate(rows):
            if row and out['since'] is None:
                out['since'] = start + index * STEP
            for name in self.AVERAGE:
                count = row['count'].get(name) if row else None
                out[name].append(round(row['sum'][name] / count, 2) if count else None)
            for name in self.PEAK:
                value = row['peak'].get(name) if row else None
                out[name].append(round(value, 2) if value is not None else None)
            out['dns'].append(row['dns'] if row else None)
        return out


def sniff(head):
    if head.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    return None


class Artwork:
    """Optional local image. Replacing the file takes effect without a restart."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.cached = None
        self.lock = threading.Lock()

    def load(self):
        if self.path is None:
            return None
        try:
            info = self.path.stat()
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= ART_LIMIT:
                return None
            key = (info.st_ino, info.st_size, info.st_mtime_ns)
            with self.lock:
                if self.cached and self.cached[0] == key:
                    return self.cached[1]
            with self.path.open('rb') as source:
                body = source.read(ART_LIMIT + 1)
        except OSError:
            return None
        kind = sniff(body[:16])
        if kind is None or len(body) > ART_LIMIT:
            return None
        loaded = {'body': body, 'type': kind, 'token': hashlib.sha256(body).hexdigest()[:16]}
        with self.lock:
            self.cached = (key, loaded)
        return loaded

    def token(self):
        loaded = self.load()
        return loaded['token'] if loaded else None


class Sampler:
    def __init__(self, interface, backup_file, artwork=None, settings=None):
        self.interface = interface
        self.backup_file = backup_file
        self.snapshot = None
        self.cpu = None
        self.net = None
        self.probes = {}
        self.probe_at = 0
        self.history = History()
        self.artwork = artwork or Artwork(None)
        self.settings = settings or {}
        self.payload = None

    def sample(self, pool):
        now = time.monotonic()
        current = attempt(cpu_ticks)
        cpu = None
        if current and self.cpu:
            span = current[0] - self.cpu[0]
            idle = current[1] - self.cpu[1]
            if span > 0 and 0 <= idle <= span:
                cpu = (span - idle) * 100 / span
        self.cpu = current

        wire = attempt(lambda: ethernet(self.interface))
        net = {'state': 'unknown', 'route': None, 'rx_bps': None, 'tx_bps': None}
        if wire:
            carrier, route, rx, tx = wire
            net.update(state='ok' if carrier and route else 'degraded' if carrier else 'offline',
                       route=route)
            if self.net:
                last, previous_rx, previous_tx = self.net
                seconds = now - last
                if seconds > 0 and rx >= previous_rx and tx >= previous_tx:
                    net.update(rx_bps=(rx - previous_rx) * 8 / seconds,
                               tx_bps=(tx - previous_tx) * 8 / seconds)
            self.net = now, rx, tx
        else:
            self.net = None

        probed = not self.probes or now - self.probe_at >= 15
        if probed:
            tasks = {key: pool.submit(func, *args) for key, func, args in (
                ('adguard', resolver, (53,)), ('unbound', resolver, (5335,)), ('tailscale', tailscale, ()))}
            self.probes = {key: task.result() for key, task in tasks.items()}
            self.probe_at = time.monotonic()
        stored = attempt(lambda: json_file(DETAILS))
        if isinstance(stored, dict) and isinstance(stored.get('at'), (int, float)):
            age = time.time() - stored['at']
            fact_state = 'ok' if 0 <= age <= 95 else 'stale'
        else:
            fact_state = 'unknown'
        fresh = stored if fact_state == 'ok' else {}
        self.snapshot = {
            'hostname': socket.gethostname(), 'at': time.time(),
            'host': {'cpu_pct': cpu, 'memory': attempt(memory), 'storage': attempt(storage),
                     'temp_c': attempt(lambda: int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000),
                     'uptime_s': attempt(lambda: float(Path('/proc/uptime').read_text().split()[0]))},
            'ethernet': net, 'probes': self.probes, 'facts_state': fact_state,
            'smart': fresh.get('smart'), 'recursive': fresh.get('recursive'),
            'local_upstream': fresh.get('local_upstream'), 'filtering': fresh.get('filtering'),
            'dns_log': fresh.get('dns_log'), 'backup': backup(self.backup_file),
        }
        self.publish(probed)

    def publish(self, probed, record=True):
        """Record the sample in history and prepare the response body once per sample."""
        snap = self.snapshot
        if record:
            dns = None
            if probed:
                dns = worst(snap['probes']['adguard']['state'], snap['probes']['unbound']['state'])
                if False in (snap.get('recursive'), snap.get('local_upstream'), snap.get('filtering')):
                    dns = worst(dns, 'degraded')
            host, net = snap['host'], snap['ethernet']
            self.history.add(snap['at'], {
                'cpu': host.get('cpu_pct'), 'temp': host.get('temp_c'), 'mem': (host.get('memory') or {}).get('pct'),
                'rx': net.get('rx_bps'), 'tx': net.get('tx_bps'),
                'dns_ms': snap['probes']['adguard'].get('ms') if probed else None}, dns)
        snap['history'] = self.history.export(snap['at'])
        snap['artwork'] = self.artwork.token()
        snap['settings'] = self.settings
        self.payload = json.dumps(snap, allow_nan=False).encode()

    def loop(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            while True:
                try:
                    self.sample(pool)
                except (TypeError, ValueError, OSError) as error:
                    print(f'Telemetry sample failed: {type(error).__name__}', flush=True)
                time.sleep(3)


def settings(config):
    minutes = config.get('ambient_minutes')
    valid = isinstance(minutes, int) and not isinstance(minutes, bool) and 1 <= minutes <= 1440
    return {'ambient_minutes': minutes if valid else None}


def make_handler(sampler, artwork, port=PORT, static=STATIC_DIR):
    """Request handler for known paths only. Every response carries the same security headers."""
    expected_host = f'127.0.0.1:{port}'
    routes = {url: (static.joinpath(name).read_bytes(), content_type) for url, name, content_type in STATIC}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def do_GET(self):
            if self.headers.get('Host') != expected_host:
                self.respond(421, b'Local dashboard only\n', 'text/plain')
                return
            path, _, query = self.path.partition('?')
            if path == '/api/metrics' and not query:
                payload = sampler.payload
                self.respond(200 if payload else 503, payload or b'{}', 'application/json')
            elif path == '/artwork' and (not query or re.fullmatch(r'v=[0-9a-f]{1,32}', query)):
                loaded = artwork.load()
                if loaded:
                    self.respond(200, loaded['body'], loaded['type'])
                else:
                    self.respond(404, b'No artwork\n', 'text/plain')
            elif not query and path in routes:
                body, content_type = routes[path]
                self.respond(200, body, content_type)
            else:
                self.respond(404, b'Not found\n', 'text/plain')

        do_HEAD = do_GET

        def respond(self, status, body, content_type):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', CSP)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    return Handler


def serve(config):
    interface = config.get('interface', 'eth0')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,15}', interface) or interface in ('.', '..'):
        raise ValueError('Invalid interface name')
    art_path = config.get('artwork', str(ARTWORK))
    if art_path is not None and not (isinstance(art_path, str) and Path(art_path).is_absolute()):
        raise ValueError('artwork must be an absolute path or null')
    artwork = Artwork(art_path)
    sampler = Sampler(interface, config.get('backup_file'), artwork, settings(config))
    server = ThreadingHTTPServer(('127.0.0.1', PORT), make_handler(sampler, artwork))
    threading.Thread(target=sampler.loop, daemon=True).start()
    server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, default=Path('/etc/rack-panel/config.json'))
    parser.add_argument('--facts', action='store_true')
    args = parser.parse_args()
    config = json_file(args.config)
    if args.facts:
        write_facts(DETAILS, Path(config.get('adguard_dir', '/opt/AdGuardHome')))
    else:
        serve(config)


if __name__ == '__main__':
    main()
