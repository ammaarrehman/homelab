from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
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


if __name__ == '__main__':
    unittest.main()
