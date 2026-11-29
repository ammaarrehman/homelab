#!/usr/bin/env python3
"""Collect read-only rack telemetry and serve a loopback-only dashboard."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import socket
import statistics
import subprocess
import threading
import time

PORT = 8743
DETAILS = Path('/run/rack-panel-facts/facts.json')
STATIC = Path(__file__).resolve().parent / 'web'
MIB = 1024 ** 2
GIB = 1024 ** 3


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


class Sampler:
    def __init__(self, interface, backup_file):
        self.interface = interface
        self.backup_file = backup_file
        self.snapshot = None
        self.cpu = None
        self.net = None
        self.probes = {}
        self.probe_at = 0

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

        if not self.probes or now - self.probe_at >= 15:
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

    def loop(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            while True:
                try:
                    self.sample(pool)
                except (TypeError, ValueError, OSError) as error:
                    print(f'Telemetry sample failed: {type(error).__name__}', flush=True)
                time.sleep(3)


def serve(config):
    interface = config.get('interface', 'eth0')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,15}', interface) or interface in ('.', '..'):
        raise ValueError('Invalid interface name')
    sampler = Sampler(interface, config.get('backup_file'))
    routes = {url: (STATIC.joinpath(name).read_bytes(), content_type) for url, name, content_type in (
        ('/', 'index.html', 'text/html; charset=utf-8'),
        ('/panel.css', 'panel.css', 'text/css; charset=utf-8'),
        ('/panel.js', 'panel.js', 'text/javascript; charset=utf-8'))}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def do_GET(self):
            if self.headers.get('Host') != f'127.0.0.1:{PORT}':
                self.respond(421, b'Local dashboard only\n', 'text/plain')
                return
            if self.path == '/api/metrics':
                snapshot = sampler.snapshot
                data = json.dumps(snapshot, allow_nan=False).encode() if snapshot else b'{}'
                self.respond(200 if snapshot else 503, data, 'application/json')
            elif self.path in routes:
                body, content_type = routes[self.path]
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
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; script-src 'self'; style-src 'self'; "
                             "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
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
