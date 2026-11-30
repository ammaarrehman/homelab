from datetime import datetime, timezone
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import panel


class PanelTests(unittest.TestCase):
    def test_period_counts_median_and_removes_identifiers_and_probes(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / 'querylog.json'
            rotated = Path(directory) / 'querylog.json.1'

            def record(offset, blocked=False, probe=False):
                return {
                    'T': datetime.fromtimestamp(now - offset, timezone.utc).isoformat(),
                    'IP': '127.0.0.1' if probe else '203.0.113.4',
                    'QH': 'cloudflare.com' if probe else 'private.invalid',
                    'Result': {'IsFiltered': True} if blocked else {},
                    'Elapsed': offset * 1000000,
                }

            current.write_text('\n'.join(json.dumps(row) for row in (
                record(12), record(8, True), record(3, probe=True), record(4000))) + '\n')
            rotated.write_text('not current data')
            os.utime(rotated, (now - 5000, now - 5000))
            result = panel.stats_from_log((current, rotated), now=now)
            self.assertEqual((result['requests'], result['blocked'], result['median_ms']), (2, 1, 10))
            self.assertFalse(result['partial'])
            self.assertNotIn('private.invalid', json.dumps(result))
            self.assertNotIn('203.0.113.4', json.dumps(result))

    def test_probe_unknown_and_invalid_signed_result(self):
        with patch.object(panel, 'dig', return_value=None):
            self.assertEqual(panel.resolver(53)['state'], 'offline')
        signed = {'status': 'NOERROR', 'authentic': False, 'ms': 5}
        bad = {'status': 'SERVFAIL', 'authentic': False}
        with patch.object(panel, 'dig', side_effect=(signed, bad)):
            self.assertEqual(panel.resolver(53)['state'], 'degraded')

    def test_backups_require_a_valid_status_file(self):
        self.assertEqual(panel.backup(None)['state'], 'unconfigured')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'backup.json'
            self.assertEqual(panel.backup(path)['state'], 'unknown')
            for state, value, age in (
                ('ok', 'success', 20), ('stale', 'success', 48 * 3600), ('degraded', 'failed', 50)):
                path.write_text(json.dumps({'at': time.time() - age, 'result': value}))
                self.assertEqual(panel.backup(path)['state'], state)


class HistoryTests(unittest.TestCase):
    def test_buckets_average_peak_and_keep_gaps(self):
        history = panel.History()
        base = 1_800_000_000  # a multiple of ten seconds
        history.add(base + 1, {'cpu': 10, 'temp': 40, 'rx': 100}, 'ok')
        history.add(base + 4, {'cpu': 30, 'temp': 44, 'rx': 300}, 'degraded')
        history.add(base + 30, {'cpu': 50, 'temp': None, 'mem': float('nan'), 'rx': float('inf'), 'tx': True})
        out = history.export(base + 31)
        self.assertEqual((out['step'], out['end'], out['since']), (10, base + 30, base))
        self.assertEqual(len(out['cpu']), panel.SLOTS)
        self.assertEqual(out['cpu'][-4:], [20, None, None, 50])
        self.assertEqual(out['temp'][-4:], [44, None, None, None])
        self.assertEqual(out['rx'][-4], 200)
        self.assertEqual(out['dns'][-4:], ['degraded', None, None, None])
        self.assertEqual((out['mem'][-1], out['rx'][-1], out['tx'][-1]), (None, None, None))
        json.dumps(out, allow_nan=False)
        self.assertTrue(all(value is None for value in out['cpu'][:-4]))

    def test_window_is_one_hour_and_drops_future_buckets_after_a_clock_jump(self):
        history = panel.History()
        base = 1_800_000_000
        history.add(base, {'cpu': 1})
        history.add(base + 3600, {'cpu': 2})
        out = history.export(base + 3600)
        self.assertEqual(out['since'], base + 3600)
        self.assertEqual([v for v in out['cpu'] if v is not None], [2])
        history.add(base + 100, {'cpu': 3})
        self.assertEqual([v for v in history.export(base + 100)['cpu'] if v is not None], [3])

    def test_publish_records_dns_latency_only_when_a_probe_ran(self):
        sampler = panel.Sampler('eth0', None)
        probes = {'adguard': {'state': 'ok', 'ms': 4}, 'unbound': {'state': 'ok', 'ms': 0},
                  'tailscale': {'state': 'ok', 'label': 'Node online'}}
        now = 1_800_000_000
        for offset, probed in ((0, True), (3, False)):
            sampler.snapshot = {'at': now + offset, 'host': {'cpu_pct': 5, 'temp_c': 40, 'memory': None},
                                'ethernet': {'rx_bps': 1, 'tx_bps': 2}, 'probes': probes, 'recursive': False}
            sampler.publish(probed)
        doc = json.loads(sampler.payload)
        self.assertEqual(doc['history']['dns_ms'][-1], 4)
        self.assertEqual(doc['history']['dns'][-1], 'degraded')
        self.assertIsNone(doc['artwork'])
        self.assertEqual(doc['settings'], {})


class ArtworkTests(unittest.TestCase):
    GIF = b'GIF89a' + b'\x00' * 20

    def test_disabled_missing_invalid_and_oversized(self):
        self.assertIsNone(panel.Artwork(None).load())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'artwork'
            self.assertIsNone(panel.Artwork(str(path)).load())
            path.write_bytes(b'<svg onload=alert(1)>')
            self.assertIsNone(panel.Artwork(str(path)).load())
            path.write_bytes(b'')
            self.assertIsNone(panel.Artwork(str(path)).load())
            self.assertIsNone(panel.Artwork(directory).load())
            with patch.object(panel, 'ART_LIMIT', 10):
                path.write_bytes(self.GIF)
                self.assertIsNone(panel.Artwork(str(path)).load())

    def test_type_comes_from_content_and_replacement_changes_the_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'artwork.png'
            path.write_bytes(self.GIF)
            art = panel.Artwork(str(path))
            first = art.load()
            self.assertEqual(first['type'], 'image/gif')
            path.write_bytes(b'RIFF\x10\x00\x00\x00WEBPVP8 ' + b'\x00' * 8)
            os.utime(path, ns=(time.time_ns() + 10**9,) * 2)
            second = art.load()
            self.assertEqual(second['type'], 'image/webp')
            self.assertNotEqual(first['token'], second['token'])
            self.assertEqual(art.token(), second['token'])

    def test_settings_accept_only_sane_ambient_minutes(self):
        self.assertEqual(panel.settings({'ambient_minutes': 10}), {'ambient_minutes': 10})
        for bad in (None, 0, -5, 2000, '10', True, 1.5):
            self.assertEqual(panel.settings({'ambient_minutes': bad}), {'ambient_minutes': None})


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        art = Path(self.directory.name) / 'artwork'
        art.write_bytes(ArtworkTests.GIF)
        sampler = panel.Sampler('eth0', None, panel.Artwork(str(art)))
        sampler.payload = b'{"at": 1}'
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), panel.make_handler(sampler, sampler.artwork, port=0))
        self.port = self.server.server_address[1]
        handler = panel.make_handler(sampler, sampler.artwork, port=self.port)
        self.server.RequestHandlerClass = handler
        self.empty = panel.make_handler(panel.Sampler('eth0', None), panel.Artwork(None), port=self.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.directory.cleanup()

    def get(self, path, host=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        connection.putrequest('GET', path, skip_host=True)
        connection.putheader('Host', host or f'127.0.0.1:{self.port}')
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response, body

    def test_routes_headers_and_host_check(self):
        response, body = self.get('/api/metrics')
        self.assertEqual((response.status, body), (200, b'{"at": 1}'))
        csp = response.getheader('Content-Security-Policy')
        for directive in ("default-src 'none'", "img-src 'self'", "font-src 'self'", "frame-ancestors 'none'"):
            self.assertIn(directive, csp)
        self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(self.get('/', host='rack.example:8743')[0].status, 421)
        self.assertEqual(self.get('/fonts/doto.woff2')[0].getheader('Content-Type'), 'font/woff2')
        for path in ('/index.html', '/../panel.py', '/fonts/OFL-Doto.txt', '/api/metrics?x=1', '/panel.css?v=1'):
            self.assertEqual(self.get(path)[0].status, 404, path)

    def test_artwork_route(self):
        response, body = self.get('/artwork?v=0123abcd')
        self.assertEqual((response.status, response.getheader('Content-Type'), body), (200, 'image/gif', ArtworkTests.GIF))
        self.assertEqual(self.get('/artwork?v=<x>')[0].status, 404)
        self.server.RequestHandlerClass = self.empty
        self.assertEqual(self.get('/artwork')[0].status, 404)
        self.assertEqual(self.get('/api/metrics')[0].status, 503)


if __name__ == '__main__':
    unittest.main()
