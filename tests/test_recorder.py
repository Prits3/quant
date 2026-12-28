"""The two-call integration, its guard rails, the runnable examples and the controlled measurement."""
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from asof_recorder import Recorder  # noqa: E402
from audit import audit, findings_csv, summarize  # noqa: E402
from measure import controlled  # noqa: E402

T = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)
H = 'decision_id,asset,feature,decision_time,available_time,max_age_hours'


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_arrival_is_stamped_at_receipt_and_cutoff_at_decision(self):
        clock = [T]
        rec = Recorder(self.tmp.name, pipeline_id='p', clock=lambda: clock[0])
        price = rec.receive('price', 1.5)
        clock[0] = T + timedelta(seconds=3)
        self.assertEqual(rec.decide('A', [price]), {'price': 1.5})
        report = rec.audit()
        self.assertEqual(report['outcome'], 'no_listed_issue')
        row = rec.path.read_text(encoding='utf-8').splitlines()[1]
        self.assertIn('2026-01-02T10:00:03+00:00,2026-01-02T10:00:00+00:00', row)
        self.assertTrue((Path(self.tmp.name) / 'sources' / f'{price.version}.gz').exists())
        for name in ('report.json', 'findings.csv', 'memo.html'):
            self.assertTrue((Path(self.tmp.name) / name).exists(), name)

    def test_fixed_cutoff_flags_data_that_arrived_after_it(self):
        rec = Recorder(self.tmp.name, pipeline_id='p', clock=lambda: T + timedelta(seconds=1))
        rec.decide('A', [rec.receive('price', 1)], cutoff=T)
        report = rec.audit()
        self.assertEqual(report['checks'], {'FUTURE_DATA': 1})
        self.assertIn('price: 1 row, worst 1 second late', summarize(report))

    def test_stored_data_cannot_be_stamped_with_the_time_it_was_loaded(self):
        rec = Recorder(self.tmp.name, pipeline_id='p', stage='backtest')
        with self.assertRaisesRegex(ValueError, 'historical'):
            rec.decide('A', [rec.receive('price', 1)], cutoff=T)
        with self.assertRaisesRegex(ValueError, 'cutoff'):
            rec.decide('A', [rec.historical('price', 1, available_time=None)])
        self.assertFalse(rec.path.exists())
        rec.decide('A', [rec.historical('price', 1, available_time=None)], cutoff=T)
        self.assertEqual(rec.audit()['checks'], {'UNKNOWN_AVAILABILITY': 1})

    def test_versions_follow_content_and_opaque_objects_need_a_name(self):
        rec = Recorder(self.tmp.name, pipeline_id='p', keep_sources=False)
        a, b = rec.receive('f', {'x': 1, 'y': 2}), rec.receive('f', {'y': 2, 'x': 1})
        self.assertEqual(a.version, b.version)
        self.assertNotEqual(a.version, rec.receive('f', {'x': 2}).version)
        with self.assertRaisesRegex(TypeError, 'version='):
            rec.receive('f', object())
        self.assertEqual(rec.receive('f', object(), version='v7').version, 'v7')
        with self.assertRaises(ValueError):
            rec.historical('f', 1, available_time=datetime(2026, 1, 1))

    def test_a_failed_write_warns_and_the_prediction_continues(self):
        rec = Recorder(self.tmp.name, pipeline_id='p')
        rec.path.mkdir()
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter('always')
            self.assertEqual(rec.decide('A', [rec.receive('f', 2)]), {'f': 2})
        self.assertIn('did not record', str(seen[-1].message))


class IsolationTest(unittest.TestCase):
    def test_a_project_with_its_own_audit_and_memo_modules_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'audit.py').write_text('MINE = 1\n', encoding='utf-8')
            (project / 'memo.py').write_text('MINE = 2\n', encoding='utf-8')
            (project / 'run.py').write_text(
                'import sys\nimport audit, memo\n'
                f'sys.path.append({str(ROOT)!r})\n'
                'from asof_recorder import Recorder, summarize\n'
                "rec = Recorder('log', pipeline_id='p')\n"
                "rec.decide('A', [rec.receive('f', 1)])\n"
                'print(summarize(rec.audit()))\n'
                'import audit, memo\nprint(audit.MINE, memo.MINE)\n', encoding='utf-8')
            done = subprocess.run([sys.executable, '-B', 'run.py'], cwd=project, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('No listed issue', done.stdout)
        self.assertIn('1 2', done.stdout)


class FreshnessTest(unittest.TestCase):
    def test_each_row_may_set_its_own_limit(self):
        old = '2025-12-01T10:00:00Z'
        text = (f'{H}\nd,A,daily,2026-01-02T10:00:00Z,{old},\nd,A,quarterly,2026-01-02T10:00:00Z,{old},2160\n'
                f'd,A,static,2026-01-02T10:00:00Z,{old},none\nd,A,bad,2026-01-02T10:00:00Z,{old},soon\n')
        report = audit(text)
        flagged = {f['feature']: sorted(i['code'] for i in f['issues']) for f in report['findings']}
        self.assertEqual(flagged, {'daily': ['STALE_DATA'], 'bad': ['INVALID_ROW', 'STALE_DATA']})
        header = findings_csv(report).splitlines()[0]
        self.assertEqual(header.count('max_age_hours'), 1)


class ExamplesTest(unittest.TestCase):
    EXPECTED = {
        'minimal.py': ['No listed issue: 0 of 1'],
        'equity_ml.py': ['2 of 5', 'FUTURE_DATA  eps_surprise: 1 row', 'UNKNOWN_AVAILABILITY  eps_surprise: 1 row'],
        'crypto_signal.py': ['2 of 5', 'FUTURE_DATA  mid_price: 1 row', 'UNKNOWN_AVAILABILITY  funding_rate: 1 row'],
        'fx_backtest.py': ['2 of 4', 'FUTURE_DATA  rate_fix: 1 row', 'UNKNOWN_AVAILABILITY  rate_fix: 1 row'],
        'energy_forecast.py': ['2 of 3', 'FUTURE_DATA  load_forecast: 1 row', 'UNKNOWN_AVAILABILITY  outage_notice: 1 row'],
    }

    def test_each_example_runs_and_reports_exactly_its_injected_cases(self):
        folder = ROOT / 'examples' / 'recorder'
        self.assertEqual(sorted(p.name for p in folder.glob('*.py')), sorted(self.EXPECTED))
        for name, lines in self.EXPECTED.items():
            with tempfile.TemporaryDirectory() as tmp:
                done = subprocess.run([sys.executable, '-B', str(folder / name), tmp], capture_output=True, text=True,
                                      timeout=60, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
            self.assertEqual(done.returncode, 0, done.stderr)
            for line in lines:
                self.assertIn(line, done.stdout, name)


class ControlledTest(unittest.TestCase):
    def test_findings_match_injected_faults_exactly(self):
        expected, found, _, _ = controlled(2000)
        self.assertGreater(len(expected), 200)
        self.assertEqual(found, expected)


if __name__ == '__main__':
    unittest.main()
