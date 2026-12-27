"""Tests for exports, malformed input, the CLI and the local HTTP service."""
import contextlib
import csv
import http.client
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import app
from audit import MAX_CSV_BYTES, audit, findings_csv, main, spreadsheet_safe

ROOT = Path(__file__).resolve().parents[1]
HEADER = 'decision_id,asset,feature,decision_time,available_time\n'
DECIDED = '2026-01-02T10:00:00Z'
GOOD = f'd1,POWER,wind,{DECIDED},2026-01-02T09:00:00Z\n'
LATE = f'd2,POWER,wind,{DECIDED},2026-01-02T12:00:00Z\n'


def example(name):
    return (ROOT / 'examples' / name).read_text(encoding='utf-8')


class EngineTest(unittest.TestCase):
    def test_stray_quote_cannot_hide_later_rows(self):
        text = HEADER.strip() + ',note\n' + GOOD.strip() + ',"oops\n' + LATE.strip() + ',x\n'
        with self.assertRaisesRegex(ValueError, 'line 2'):
            audit(text)

    def test_oversized_field_is_a_readable_error(self):
        with self.assertRaisesRegex(ValueError, 'Cannot parse'):
            audit(HEADER + 'x' * 140000 + GOOD)

    def test_unusable_timestamps_are_flagged_not_crashing_or_passing(self):
        for value in ['0001-01-01T00:00:00+01:00', '2026-01-02_09:00:00Z', '2026-01-02',
                      '2026-13-01T00:00:00Z', '2026-01-02T10:00:00.0000001Z', '2026-01-02T09:00:00+99:00']:
            with self.subTest(value=value):
                report = audit(HEADER + GOOD.replace('2026-01-02T09:00:00Z', value))
                self.assertEqual(report['checks'], {'INVALID_AVAILABLE_TIME': 1})
                self.assertEqual(report['outcome'], 'insufficient_metadata')

    def test_accepted_timestamp_spellings(self):
        for value in ['2026-01-02T09:00Z', '2026-01-02 09:00:00+00', '2026-01-02T10:00:00+0100',
                      '2026-01-02T09:00:00.123456000Z', '2026-01-02T09:00:00.5Z']:
            with self.subTest(value=value):
                self.assertEqual(audit(HEADER + GOOD.replace('2026-01-02T09:00:00Z', value))['checks'], {})

    def test_invalid_decision_time(self):
        report = audit(HEADER + GOOD.replace(DECIDED, '2026-01-02T10:00:00'))
        self.assertEqual(report['checks'], {'INVALID_DECISION_TIME': 1})
        self.assertIsNone(report['findings'][0]['difference_seconds'])

    def test_equal_times_and_equivalent_offsets(self):
        text = HEADER + GOOD.replace('2026-01-02T09:00:00Z', '2026-01-02T11:00:00+01:00')
        self.assertEqual(audit(text)['outcome'], 'no_listed_issue')
        report = audit(text, safety_seconds=1)
        self.assertEqual(report['checks'], {'SAFETY_MARGIN': 1})
        self.assertIn('same instant', report['findings'][0]['issues'][0]['detail'])

    def test_line_endings_blank_lines_and_multiline_fields(self):
        self.assertEqual(audit((HEADER + GOOD).replace('\n', '\r'))['rows'], 1)
        self.assertEqual(audit((HEADER + GOOD).replace('\n', '\r\n'))['rows'], 1)
        text = HEADER.strip() + ',note\n\n' + GOOD.strip() + ',"two\nlines"\n' + LATE.strip() + ',x\n'
        self.assertEqual([f['row'] for f in audit(text)['findings']], [5])

    def test_multiple_findings_count_rows_once_per_category(self):
        report = audit(HEADER + LATE + LATE)
        self.assertEqual(report['flagged_rows'], 2)
        self.assertEqual(report['category_rows'],
                         {'timing_violation': 2, 'unassessable': 0, 'other_review': 1})
        self.assertEqual(report['findings'][0]['difference_seconds'], 7200)
        self.assertEqual(report['findings'][0]['issues'][0]['detail'], 'Available 2 hours after decision.')

    def test_outcomes_for_examples(self):
        self.assertEqual(audit(example('clean_features.csv'))['outcome'], 'no_listed_issue')
        self.assertEqual(audit(example('energy_features.csv'))['outcome'], 'issues_detected')
        with self.assertRaisesRegex(ValueError, 'no data rows'):
            audit(example('template.csv'))

    def test_committed_example_reports_are_current(self):
        for source, stem in [('energy_features.csv', 'expected'), ('clean_features.csv', 'clean')]:
            report = audit(example(source), dataset=source)
            name = 'expected-report.json' if stem == 'expected' else 'clean-report.json'
            self.assertEqual(json.loads(example(name)), report)
            with (ROOT / 'examples' / f'{stem}-findings.csv').open(encoding='utf-8', newline='') as handle:
                self.assertEqual(handle.read(), findings_csv(report))

    def test_report_records_settings_used(self):
        self.assertEqual(audit(HEADER + GOOD, '6', '2.5')['settings'],
                         {'max_age_hours': 6.0, 'safety_seconds': 2.5})

    def test_bad_settings_are_readable(self):
        for value in ['', 'abc', None, True, 10 ** 400, float('nan')]:
            with self.subTest(value=str(value)[:20]), self.assertRaisesRegex(ValueError, 'Freshness'):
                audit(HEADER + GOOD, value)

    def test_size_and_row_limits(self):
        with self.assertRaisesRegex(ValueError, 'larger than'):
            audit('x' * (MAX_CSV_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'Limit is'):
            audit(HEADER + 'a\n' * 100001)


class ExportTest(unittest.TestCase):
    def test_formula_prefixes_are_neutralised(self):
        for value in ['=1+1', '+1', '-1', '@SUM(A1)', '  =1', '\t=1', '\r=1', '\n=1', '＝1']:
            with self.subTest(value=repr(value)):
                self.assertEqual(spreadsheet_safe(value), "'" + value)
        self.assertEqual(spreadsheet_safe('wind'), 'wind')

    def test_uploaded_text_is_escaped_and_computed_numbers_are_not(self):
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(HEADER.strip().split(','))
        writer.writerow(['=HYPERLINK("http://x")', '@a', '+f,"q"', DECIDED, '2026-01-02T09:00:00Z'])
        report = audit(out.getvalue(), max_age_hours=0.5, dataset='=evil.csv')
        row, = csv.DictReader(io.StringIO(findings_csv(report), newline=''))
        self.assertEqual(row['decision_id'], '\'=HYPERLINK("http://x")')
        self.assertEqual((row['asset'], row['feature'], row['dataset']), ("'@a", '\'+f,"q"', "'=evil.csv"))
        self.assertEqual(row['difference_seconds'], '-3600.0')

    def test_export_includes_every_finding(self):
        report = audit(HEADER + LATE * 700)
        rows = list(csv.DictReader(io.StringIO(findings_csv(report), newline='')))
        self.assertEqual(len(rows), sum(report['checks'].values()))
        self.assertEqual(len(report['findings']), 700)


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                return main([str(a) for a in args])
            except SystemExit as exc:
                return exc.code

    def test_exit_codes(self):
        examples = ROOT / 'examples'
        self.assertEqual(self.run_cli(examples / 'clean_features.csv'), 0)
        self.assertEqual(self.run_cli(examples / 'energy_features.csv'), 1)
        self.assertEqual(self.run_cli(examples / 'template.csv'), 2)
        self.assertEqual(self.run_cli(examples / 'missing.csv'), 2)
        self.assertEqual(self.run_cli(examples / 'clean_features.csv', '--max-age-hours', 'x'), 2)

    def test_output_errors_exit_2_and_input_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'in.csv'
            source.write_text(HEADER + LATE, encoding='utf-8')
            self.assertEqual(self.run_cli(source, '--output', Path(tmp) / 'no' / 'x.json'), 2)
            self.assertEqual(self.run_cli(source, '--csv-output', source), 2)
            self.assertEqual(source.read_text(encoding='utf-8'), HEADER + LATE)
            source.write_bytes(b'\xff\xfe\x00')
            self.assertEqual(self.run_cli(source), 2)


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, response.read().decode('utf-8')
        finally:
            conn.close()

    def post(self, payload, **headers):
        body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        status, text = self.request('POST', '/audit', body, headers)
        return status, json.loads(text)

    def test_bound_to_loopback(self):
        self.assertEqual(self.server.server_address[0], '127.0.0.1')

    def test_static_routes(self):
        for path in app.FILES:
            self.assertEqual(self.request('GET', path)[0], 200, path)
        for path in ['/audit.py', '/../audit.py']:
            self.assertEqual(self.request('GET', path)[0], 404, path)

    def test_audit_returns_report_and_csv_with_settings_used(self):
        status, data = self.post({'csv': HEADER + LATE, 'max_age_hours': 3, 'safety_seconds': 4, 'dataset': 'a.csv'})
        self.assertEqual(status, 200)
        self.assertEqual(data['report']['settings'], {'max_age_hours': 3.0, 'safety_seconds': 4.0})
        self.assertEqual(data['findings_csv'], findings_csv(data['report']))

    def test_invalid_uploads(self):
        cases = [('not json', 'file'), ('[1]', 'file'), ('[' * 100000, 'file'), ({'csv': 5}, 'file'),
                 ({'csv': ''}, 'file'), ({'csv': HEADER + GOOD, 'max_age_hours': ''}, 'age'),
                 ({'csv': HEADER + GOOD, 'safety_seconds': -1}, 'buffer'), (b'\xff\xfe\xfd', 'file')]
        for payload, field in cases:
            with self.subTest(payload=str(payload)[:40]):
                status, data = self.post(payload)
                self.assertEqual((status, data['field']), (400, field))
                self.assertNotIn('Traceback', data['error'])
        self.assertEqual(self.post('')[0], 400)
        self.assertEqual(self.post(b'x' * (app.MAX_BYTES + 1))[0], 413)

    def test_foreign_origin_and_host_rejected(self):
        payload = {'csv': HEADER + GOOD}
        self.assertEqual(self.post(payload, Origin='https://example.com')[0], 403)
        self.assertEqual(self.post(payload, Host='example.com')[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Host': 'example.com'})[0], 403)
        self.assertEqual(self.post(payload, Origin=f'http://localhost:{self.port}')[0], 200)


class PageTest(unittest.TestCase):
    def test_page_never_inserts_html(self):
        page = (ROOT / 'index.html').read_text(encoding='utf-8')
        for unsafe in ['innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(']:
            self.assertNotIn(unsafe, page)


if __name__ == '__main__':
    unittest.main()
