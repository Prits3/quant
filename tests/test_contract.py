"""The common contract across markets (synthetic fixtures, not live integrations)."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
import warnings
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

    def test_refuses_bad_stage_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'log.csv'
            with self.assertRaises(ValueError):
                selection_log.SelectionLog(path).record(decision_id='d', asset='A', decision_time=self.NOW,
                                                        stage='prod', features=[('f', None, '')])
            self.assertFalse(path.exists())


class MigrationTest(unittest.TestCase):
    NOW = datetime(2026, 1, 2, 10, tzinfo=timezone.utc)
    OLD = ('decision_id,asset,feature,decision_time,available_time,version\r\n'
           'd0,A,f,2026-01-01T10:00:00+00:00,,v0\r\n')

    def record(self, path, decision='d1', **kwargs):
        return selection_log.SelectionLog(path).record(decision_id=decision, asset='A', decision_time=self.NOW,
                                                       features=[('f', self.NOW, 'v1')], **kwargs)

    def old_log(self, tmp):
        path = Path(tmp) / 'selection_log.csv'
        path.write_text(self.OLD, encoding='utf-8', newline='')
        return path

    def test_existing_integration_keeps_appending_to_its_old_log(self):
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
            warnings.simplefilter('error')
            path = self.old_log(tmp)
            self.assertEqual(self.record(path), path)
            text = path.read_bytes().decode()
            self.assertTrue(text.startswith(self.OLD))
            self.assertEqual(audit(text)['rows'], 2)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_new_fields_go_to_a_versioned_file_and_the_old_one_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.old_log(tmp)
            for decision in ('d1', 'd2'):
                with self.assertWarnsRegex(UserWarning, r'selection_log\.v2\.csv.*unchanged'):
                    written = self.record(path, decision, stage='inference')
            self.assertEqual(written.name, 'selection_log.v2.csv')
            self.assertEqual(path.read_bytes().decode(), self.OLD)
            report = audit(written.read_text(encoding='utf-8'))
            self.assertEqual((report['rows'], report['provenance']['stages']), (2, ['inference']))

    def test_unrelated_columns_rotate_past_every_incompatible_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'selection_log.csv'
            for name in ('selection_log.csv', 'selection_log.v2.csv'):
                (Path(tmp) / name).write_text('a,b\n1,2\n', encoding='utf-8', newline='')
            with self.assertWarns(UserWarning):
                self.assertEqual(self.record(path).name, 'selection_log.v3.csv')
            self.assertEqual(path.read_text(encoding='utf-8'), 'a,b\n1,2\n')


class SameContractEverywhereTest(unittest.TestCase):
    """CLI and helper accept each example exactly as the audit function does (the UI is in tests/browser)."""

    def test_cli_and_helper_agree_with_the_function(self):
        for path in sorted((ROOT / 'examples' / 'pipelines').glob('*.csv')):
            expected = audit(path.read_text(encoding='utf-8'), max_age_hours=2880)
            cli = subprocess.run([sys.executable, '-B', str(ROOT / 'audit.py'), str(path), '--max-age-hours', '2880'],
                                 capture_output=True, text=True)
            self.assertEqual((cli.returncode, json.loads(cli.stdout)['checks']), (1, expected['checks']), path.name)
            when = lambda v: datetime.fromisoformat(v.replace('Z', '+00:00')) if v else None
            with tempfile.TemporaryDirectory() as tmp, path.open(encoding='utf-8', newline='') as handle:
                out = Path(tmp) / 'log.csv'
                for r in csv.DictReader(handle):
                    selection_log.SelectionLog(out).record(
                        decision_id=r['decision_id'], asset=r['asset'], decision_time=when(r['decision_time']),
                        pipeline_id=r['pipeline_id'], run_id=r['run_id'], stage=r['stage'],
                        features=[{'feature': r['feature'], 'available_time': when(r['available_time']),
                                   'version': r['version'], 'source': r['source'], 'event_time': when(r['event_time'])}])
                again = audit(out.read_text(encoding='utf-8'), max_age_hours=2880)
            filled = lambda r: {k: v['rows_with_value'] for k, v in r['provenance']['fields'].items()}
            self.assertEqual((again['checks'], filled(again), again['provenance']['stages']),
                             (expected['checks'], filled(expected), expected['provenance']['stages']), path.name)


if __name__ == '__main__':
    unittest.main()
