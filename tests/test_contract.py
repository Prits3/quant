"""The common contract across markets (synthetic fixtures, not live integrations)."""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'integrations'))
import selection_log  # noqa: E402
from audit import OPTIONAL, STAGES, audit, findings_csv  # noqa: E402
from memo import build_memo  # noqa: E402

HEADER = 'decision_id,asset,feature,decision_time,available_time'
T = '2026-01-02T10:00:00Z'


class FixtureTest(unittest.TestCase):
    def test_each_market_has_a_clean_a_late_and_an_unknown_row(self):
        files = sorted((ROOT / 'examples' / 'pipelines').glob('*.csv'))
        self.assertEqual(len(files), 4)
        for path in files:
            report = audit(path.read_text(encoding='utf-8'), max_age_hours=24 * 120, dataset=path.name)
            self.assertEqual(report['checks'], {'FUTURE_DATA': 1, 'UNKNOWN_AVAILABILITY': 1}, path.name)
            self.assertEqual((report['rows'], report['rows_without_detected_issues']), (3, 1), path.name)
            self.assertEqual(len(report['provenance']['stages']), 1)
            self.assertIn('Preprocessing fitted only on training data', report['not_assessed'])

    def test_future_event_time_is_not_a_finding(self):
        report = audit(f'{HEADER},event_time\nd,A,f,{T},2026-01-02T09:00:00Z,2026-01-03T00:00:00Z\n')
        self.assertEqual(report['outcome'], 'no_listed_issue')


class ContractTest(unittest.TestCase):
    def test_absent_and_empty_provenance_stay_unknown(self):
        report = audit(f'{HEADER},run_id\nd,A,f,{T},{T},\n')
        fields = report['provenance']['fields']
        self.assertEqual(fields['run_id'], {'column': True, 'rows_with_value': 0, 'rows_unknown': 1})
        self.assertEqual(fields['stage'], {'column': False, 'rows_with_value': 0, 'rows_unknown': 1})
        self.assertEqual(report['provenance']['runs'], [])

    def test_runs_and_stages_are_not_compared_with_each_other(self):
        text = (f'{HEADER},run_id,stage\nd,A,f,{T},{T},r1,training\n'
                f'd,A,f,2026-01-02T11:00:00Z,{T},r2,backtest\n')
        self.assertEqual(audit(text)['checks'], {})
        same = f'{HEADER},run_id\nd,A,f,{T},{T},r1\nd,A,f,{T},{T},r1\n'
        self.assertEqual(audit(same)['checks'], {'DUPLICATE_SELECTION': 1})

    def test_unrecognized_stage_is_reported_not_guessed(self):
        report = audit(f'{HEADER},stage\nd,A,f,{T},{T},prod\n')
        self.assertEqual(report['provenance']['unrecognized_stage_rows'], 1)

    def test_exports_carry_provenance_and_neutralise_formulas(self):
        text = f'{HEADER},pipeline_id,source\nd,A,f,{T},,p1,=cmd()\n'
        report = audit(text)
        exported = findings_csv(report)
        self.assertIn('"pipeline_id","source"', exported.splitlines()[0])
        self.assertIn("\'=cmd()", exported)
        self.assertIn('Not checked:', build_memo(report, text))


class HelperTest(unittest.TestCase):
    NOW = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)

    def test_round_trip_with_every_field(self):
        self.assertEqual(selection_log.STAGES, STAGES)
        self.assertTrue(set(OPTIONAL) <= set(selection_log.COLUMNS))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log.csv'
            selection_log.SelectionLog(path).record(
                decision_id='d', asset='XYZ', decision_time=self.NOW, pipeline_id='p', run_id='r', stage='training',
                features=[{'feature': 'f', 'available_time': self.NOW - timedelta(minutes=1), 'source': 's',
                           'version': 'v', 'event_time': self.NOW + timedelta(days=1)}, ('g', None, 'v')])
            report = audit(path.read_text(encoding='utf-8'))
        self.assertEqual(report['checks'], {'UNKNOWN_AVAILABILITY': 1})
        self.assertEqual((report['provenance']['pipelines'], report['provenance']['stages']), (['p'], ['training']))

    def test_refuses_bad_stage_and_mismatched_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log.csv'
            log = selection_log.SelectionLog(path)
            with self.assertRaises(ValueError):
                log.record(decision_id='d', asset='A', decision_time=self.NOW, stage='prod', features=[('f', None, '')])
            self.assertFalse(path.exists())
            path.write_text('a,b\n1,2\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                log.record(decision_id='d', asset='A', decision_time=self.NOW, features=[('f', None, '')])
            self.assertEqual(path.read_text(encoding='utf-8'), 'a,b\n1,2\n')


if __name__ == '__main__':
    unittest.main()
