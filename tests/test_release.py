"""Tests for the static demo, explanations, on-demand CSV and the logging example."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'integrations')]

import app  # noqa: E402
from audit import CHECKS, audit, findings_csv  # noqa: E402
from build_demo import build  # noqa: E402
from selection_log import SelectionLog  # noqa: E402


def sample():
    return (ROOT / 'examples' / 'energy_features.csv').read_text(encoding='utf-8')


class DemoTest(unittest.TestCase):
    def test_committed_site_matches_the_engine_and_page(self):
        for name, text in build().items():
            with (ROOT / 'site' / name).open(encoding='utf-8', newline='') as handle:
                self.assertEqual(handle.read(), text, f'site/{name} is stale: run tools/build_demo.py')

    def test_walkthrough_claims_match_the_sample(self):
        lines = sample().splitlines()
        self.assertEqual(lines[1].split(',')[2:6], ['wind_forecast', '2026-01-02T10:00:00Z',
                         '2026-01-02T09:00:00Z', '2026-01-02T16:00:00Z'])
        self.assertEqual(lines[2].split(',')[2:6], ['revised_generation', '2026-01-02T10:00:00Z',
                         '2026-01-02T12:00:00Z', '2026-01-02T09:00:00Z'])
        flagged = {f['row']: [i['code'] for i in f['issues']] for f in audit(sample())['findings']}
        self.assertNotIn(2, flagged)
        self.assertEqual(flagged[3], ['FUTURE_DATA'])


class ExplanationTest(unittest.TestCase):
    def test_every_check_is_explained_once_per_report(self):
        report = audit(sample())
        self.assertEqual(set(report['reference']), set(report['checks']))
        for code, fields in CHECKS.items():
            self.assertTrue(all(fields), code)
        self.assertNotIn('action', report['findings'][0]['issues'][0])
        ran = {c['code']: c for c in report['checks_run']}
        self.assertEqual(set(ran), set(CHECKS))
        self.assertEqual({c: v['findings'] for c, v in ran.items() if v['findings']}, report['checks'])
        self.assertFalse(ran['SAFETY_MARGIN']['active'])


class ExportEndpointTest(unittest.TestCase):
    def test_csv_is_generated_on_request_with_the_same_settings(self):
        server = app.make_server(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
            conn.request('POST', '/export-csv', json.dumps(
                {'csv': sample(), 'safety_seconds': 5, 'dataset': 'x.csv'}))
            response = conn.getresponse()
            body = response.read().decode('utf-8')
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(response.status, 200)
        self.assertTrue(response.getheader('Content-Type').startswith('text/csv'))
        self.assertEqual(body, findings_csv(audit(sample(), safety_seconds=5, dataset='x.csv')))


class SelectionLogTest(unittest.TestCase):
    NOW = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)

    def test_output_is_auditable_and_unknown_stays_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log.csv'
            for decision in ('d1', 'd2'):
                SelectionLog(path).record(decision_id=decision, asset='A', decision_time=self.NOW,
                                          features=[('f', self.NOW, 'v1'), ('g', None, 'v1')])
            report = audit(path.read_text(encoding='utf-8'))
        self.assertEqual((report['rows'], report['checks']), (4, {'UNKNOWN_AVAILABILITY': 2}))

    def test_naive_or_missing_times_are_refused_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log.csv'
            for decided, available in [(None, self.NOW), (datetime(2026, 1, 2), self.NOW),
                                       (self.NOW, datetime(2026, 1, 2))]:
                with self.assertRaises(ValueError):
                    SelectionLog(path).record(decision_id='d', asset='A', decision_time=decided,
                                              features=[('f', available, 'v')])
            self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()
