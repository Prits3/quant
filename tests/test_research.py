"""Future-data test, chronological experiments, holdout lock and agent guardrails. No model calls."""
import contextlib
import io
import json
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import experiment as ex  # noqa: E402
import future_check as fc  # noqa: E402
import research  # noqa: E402
from research_agents import verify_claims  # noqa: E402
from swarm import AgentError, Budget  # noqa: E402

EXAMPLES = ROOT / 'examples' / 'research'
STOCK = EXAMPLES / 'data' / 'synthetic_stock.csv'
try:
    import pandas
except ImportError:
    pandas = None

HEADER = 'HORIZON = 1\nTASK = "regression"\nATOL, RTOL = 1e-9, 1e-9\n'


def quietly(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        rows = ['timestamp,close'] + [f'2026-01-{1 + i // 24:02d}T{i % 24:02d}:00:00+00:00,{100 + (i * 7) % 13 + i * 0.1}'
                                      for i in range(240)]
        self.data = self.write('data.csv', '\n'.join(rows) + '\n')

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return path

    def adapter(self, body, header=HEADER, name='adapter.py'):
        return self.write(name, header + textwrap.dedent(body))

    def column(self, expression, **options):
        """A one-column adapter: `c` is the list of closes, `i` the row."""
        path = self.adapter(f'''
            def compute_features(data):
                c = [r["close"] for r in data]
                return [{{"timestamp": r["timestamp"], "f": {expression}}} for i, r in enumerate(data)]
        ''')
        return fc.run_check(path, self.data, **options)


class FutureDataTest(Base):
    def test_each_kind_of_look_ahead_is_reported_and_trailing_is_not(self):
        cases = {'negative shift': 'c[i + 1] if i + 1 < len(c) else None',
                 'centred window': 'sum(c[i - 1:i + 2]) / 3 if 0 < i < len(c) - 1 else None',
                 'full-sample normalisation': '(c[i] - sum(c) / len(c))',
                 'backward fill': 'next((c[j] for j in range(i, len(c)) if j % 50 == 0), None)'}
        for name, expression in cases.items():
            with self.subTest(name):
                result = self.column(expression)
                self.assertEqual(result['status'], 'potential_dependency')
                self.assertGreater(result['findings_total'], 0)
                first = result['findings'][0]
                self.assertLessEqual(fc.parse_time(first['timestamp']), fc.parse_time(first['cutoff']))
        clean = self.column('sum(c[max(0, i - 4):i + 1]) / 5')
        self.assertEqual((clean['status'], clean['findings_total']), ('no_change_detected', 0))
        self.assertGreater(clean['compared_cells'], 1000)

    def test_bundled_examples_across_three_calendars(self):
        for dataset in ('synthetic_stock.csv', 'synthetic_crypto.csv', 'synthetic_fx.csv'):
            with self.subTest(dataset):
                flawed = fc.run_check(EXAMPLES / 'flawed_adapter.py', EXAMPLES / 'data' / dataset)
                self.assertEqual(set(flawed['by_column']), {'shifted_return', 'centred_mean_5', 'full_zscore'})
                clean = fc.run_check(EXAMPLES / 'clean_adapter.py', EXAMPLES / 'data' / dataset)
                self.assertEqual(clean['status'], 'no_change_detected')

    def test_reproduction_options_narrow_to_the_finding(self):
        first = fc.run_check(EXAMPLES / 'flawed_adapter.py', STOCK)['findings'][0]
        again = fc.run_check(EXAMPLES / 'flawed_adapter.py', STOCK, cutoffs=[first['cutoff']],
                             columns=[first['column']])
        self.assertEqual(list(again['by_column']), [first['column']])
        self.assertIn(first, [{**f} for f in again['findings']])

    def test_tolerance_decides_and_must_be_stated(self):
        expression = 'c[i] + len(c) * 1e-12'
        self.assertEqual(self.column(expression, atol=1e-6, rtol=0.0)['status'], 'no_change_detected')
        self.assertEqual(self.column(expression, atol=0.0, rtol=0.0)['status'], 'potential_dependency')
        path = self.adapter('def compute_features(data):\n    return []\n', header='')
        with self.assertRaisesRegex(fc.CheckError, 'tolerances'):
            fc.run_check(path, self.data)

    def test_non_deterministic_and_stateful_functions_are_inconclusive(self):
        random = self.column('__import__("random").random()')
        self.assertEqual(random['status'], 'inconclusive')
        state = self.column('c[i] + __import__("sys").modules["random"].__dict__.setdefault("_asof_n", []).append(1) '
                            'if False else c[i]')
        self.assertEqual(state['status'], 'no_change_detected')
        ignores_argument = self.adapter(f'''
            import csv
            def compute_features(data):
                with open({str(self.data)!r}) as handle:
                    return [{{"timestamp": r["timestamp"], "f": 1.0}} for r in csv.DictReader(handle)]
        ''')
        self.assertEqual(fc.run_check(ignores_argument, self.data)['status'], 'inconclusive')

    def test_targets_are_removed_from_the_input_and_the_comparison(self):
        leaky = self.write('labelled.csv', self.data.read_text().replace('close\n', 'close,target\n', 1)
                           .replace('\n2026', ',0\n2026').replace(',0\n2026', '\n2026', 1))
        path = self.adapter('''
            TARGET_COLUMNS = ["target"]
            def compute_features(data):
                return [{"timestamp": r["timestamp"], "seen": float("target" in r), "target": i + len(data)}
                        for i, r in enumerate(data)]
        ''')
        result = fc.run_check(path, leaky)
        self.assertEqual((result['columns'], result['excluded_columns'], result['status']),
                         (['seen'], ['target'], 'no_change_detected'))

    def test_failures_never_look_like_a_pass(self):
        cases = {'raises': 'def compute_features(data):\n    raise KeyError("x")\n',
                 'repeated timestamp': 'def compute_features(data):\n    return [{"timestamp": "2026-01-01", "f": 1}] * 2\n',
                 'wrong shape': 'def compute_features(data):\n    return 3\n'}
        for name, body in cases.items():
            with self.subTest(name), self.assertRaises(fc.CheckError):
                fc.run_check(self.adapter(body), self.data)

    @unittest.skipUnless(pandas, 'pandas not installed')
    def test_pandas_template_and_operations(self):
        self.assertEqual(fc.run_check(EXAMPLES / 'adapter_template.py', STOCK)['status'], 'no_change_detected')
        path = self.adapter('''
            import pandas as pd
            def load_data(path):
                return pd.read_csv(path, parse_dates=["timestamp"], index_col="timestamp")
            def compute_features(data):
                c = data["close"]
                return pd.DataFrame({"shift": c.shift(-1), "centre": c.rolling(5, center=True).mean(),
                                     "norm": (c - c.mean()) / c.std(), "bfill": c.where(c.index.hour == 0).bfill(),
                                     "daily": c.resample("D").transform("last"),
                                     "trail": c.rolling(5).mean(), "ewm": c.ewm(span=10).mean()})
        ''')
        result = fc.run_check(path, self.data)
        self.assertEqual(set(result['by_column']), {'shift', 'centre', 'norm', 'bfill', 'daily'})

    def test_availability_is_separate_and_optional(self):
        plain = research.check(EXAMPLES / 'clean_adapter.py', STOCK, self.tmp / 'a')
        self.assertEqual(plain['availability']['status'], 'not_assessed')
        path = self.write('avail.py', (EXAMPLES / 'clean_adapter.py').read_text() + textwrap.dedent('''
            def availability(data):
                return [{"decision_id": "d", "asset": "A", "feature": "f",
                         "decision_time": "2026-01-01T10:00:00Z", "available_time": "2026-01-01T11:00:00Z"}]
        '''))
        run = research.check(path, STOCK, self.tmp / 'b')
        self.assertEqual(run['availability']['checks'], {'FUTURE_DATA': 1})
        self.assertEqual(run['check']['status'], 'no_change_detected')


class SplitTest(unittest.TestCase):
    def samples(self, n=200):
        return [{'position': i, 'time': (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat(),
                 'x': [float(i % 7)], 'y': float(i % 3)} for i in range(n)]

    def test_no_label_period_reaches_a_later_block(self):
        for horizon in (1, 5, 20):
            development, holdout, folds = ex.splits(self.samples(), horizon)
            self.assertLess(development[-1]['position'] + horizon, holdout[0]['position'])
            for train, scored in folds:
                self.assertLess(train[-1]['position'] + horizon, scored[0]['position'])
                self.assertLess(scored[-1]['position'], holdout[0]['position'])

    def test_preprocessing_is_fitted_on_training_rows_only(self):
        train, later = self.samples(100), self.samples(160)[100:]
        config = {'alpha': 1.0, 'features': [], 'train_window': 0}
        alone = ex.predict(None, config, ['f'], train, later[:1])
        together = ex.predict(None, config, ['f'], train, later[:1] + [{**later[1], 'x': [1e9]}])
        self.assertEqual(alone[0], together[0])

    def test_ridge_recovers_a_linear_relation(self):
        X = [[float(i), float(i % 5)] for i in range(60)]
        model = ex.ridge_fit(X, [2 * a - 3 * b + 1 for a, b in X], {'alpha': 1e-6})
        self.assertAlmostEqual(ex.ridge_predict(model, [[10.0, 2.0]])[0], 15.0, places=3)

    def test_candidate_allowlist_rejects_rather_than_adjusts(self):
        accepted, rejected = ex.validate_candidates([
            {'name': 'ok', 'alpha': 3, 'features': ['f'], 'train_window': 0},
            {'name': 'code', 'alpha': 1, 'features': [], 'train_window': 0, 'python': 'import os'},
            {'name': 'huge', 'alpha': 1e9, 'features': [], 'train_window': 0},
            {'name': 'leak', 'alpha': 1, 'features': ['target'], 'train_window': 0},
            {'name': 'ok2', 'alpha': 1, 'features': [], 'train_window': 60},
            {'name': 'third', 'alpha': 1, 'features': [], 'train_window': 0}], ['f'])
        self.assertEqual([c['name'] for c in accepted], ['ok', 'ok2'])
        self.assertEqual(len(rejected), 4)


class WorkflowTest(Base):
    def test_clean_run_is_reproducible_and_the_holdout_is_used_once(self):
        args = (EXAMPLES / 'clean_adapter.py', STOCK, self.tmp / 'r')
        first = quietly(research.pipeline, *args)
        second = quietly(research.pipeline, *args)
        self.assertFalse(first['experiment']['holdout']['repeat_of_recorded_result'])
        self.assertTrue(second['experiment']['holdout']['repeat_of_recorded_result'])
        self.assertEqual(first['experiment']['results'], second['experiment']['results'])
        self.assertEqual(len(first['experiment']['results']), 3)
        quietly(research.run_experiment, self.tmp / 'r', [{'name': 'other', 'alpha': 7}])
        with self.assertRaisesRegex(ex.ExperimentError, 'already scored'):
            research.finalize(self.tmp / 'r')

    def test_flagged_features_block_experiments(self):
        run = quietly(research.pipeline, EXAMPLES / 'flawed_adapter.py', STOCK, self.tmp / 'f')
        self.assertIsNone(run['experiment'])
        with self.assertRaisesRegex(ex.ExperimentError, 'blocked'):
            research.run_experiment(self.tmp / 'f')

    def test_a_target_reaching_past_the_horizon_is_refused(self):
        text = (EXAMPLES / 'clean_adapter.py').read_text().replace('close[i + 1] / close[i]) if i + 1',
                                                                   'close[i + 3] / close[i]) if i + 3')
        research.check(self.write('long.py', text), STOCK, self.tmp / 'h')
        with self.assertRaisesRegex(fc.CheckError, 'HORIZON'):
            research.run_experiment(self.tmp / 'h')

    def test_changed_inputs_need_a_new_check(self):
        data = self.write('copy.csv', STOCK.read_text())
        research.check(EXAMPLES / 'clean_adapter.py', data, self.tmp / 'c')
        data.write_text(data.read_text() + '2027-01-01T21:00:00+00:00,100\n')
        with self.assertRaisesRegex(fc.CheckError, 'changed since the check'):
            research.run_experiment(self.tmp / 'c')

    def test_command_exit_codes(self):
        def run(adapter):
            return quietly(research.main, ['check', '--adapter', str(EXAMPLES / adapter), '--data', str(STOCK),
                                           '--out', str(self.tmp / adapter)])
        self.assertEqual((run('clean_adapter.py'), run('flawed_adapter.py')), (0, 1))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run('missing.py'), 2)


class ScreenTest(Base):
    def prices(self, extra=''):
        import math
        import random
        rng, price, rows = random.Random(7), 100.0, []
        for i in range(300):
            opened = price
            price *= math.exp(rng.gauss(0, 0.01))
            rows.append([(datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)).isoformat(), opened, price])
        lines = ['timestamp,open,close' + (',' + extra if extra else '')]
        for i, (t, o, c) in enumerate(rows):
            later = rows[i + 1][2] if i + 1 < len(rows) else None
            values = {'next_close': later, 'edge': None if later is None else (later / c - 1) * 3 + 1,
                      'lag_close': rows[i - 1][2] if i else None}
            lines.append(','.join([t, str(o), str(c)] + ['' if values[n] is None else str(values[n])
                                                         for n in filter(None, extra.split(','))]))
        return self.write('prices.csv', '\n'.join(lines) + '\n')

    def check(self, column, stamp='', extra=''):
        path = self.adapter(stamp + f'''
def compute_features(data):
    return [{{"timestamp": r["timestamp"], "f": {column}}} for i, r in enumerate(data)]
''')
        return fc.run_check(path, self.prices(extra))

    def test_open_stamped_bars_using_their_own_close_are_reported(self):
        uses_close = self.check('r["close"]', 'ROW_STAMP = "open"')
        self.assertEqual(uses_close['status'], 'potential_dependency')
        self.assertEqual(uses_close['findings_total'], 0)   # truncation alone cannot see it
        self.assertEqual(len(uses_close['row_stamp']['findings']), len(uses_close['cutoffs']))
        for column in ('r["open"]', 'data[i - 1]["close"] if i else None'):
            self.assertEqual(self.check(column, 'ROW_STAMP = "open"')['status'], 'no_change_detected')

    def test_row_timing_is_never_guessed(self):
        self.assertEqual(self.check('r["close"]')['row_stamp']['status'], 'not_assessed')
        self.assertEqual(self.check('r["close"]', 'ROW_STAMP = "close"')['status'], 'no_change_detected')
        with self.assertRaisesRegex(fc.CheckError, 'ROW_STAMP'):
            self.check('r["close"]', 'ROW_STAMP = "Open"')

    def test_precomputed_future_columns_warn_and_honest_ones_do_not(self):
        for extra in ('next_close', 'edge'):
            result = self.check('r["close"]', extra=extra)
            self.assertIn(extra, [w['column'] for w in result['warnings']], extra)
            self.assertEqual(result['status'], 'no_change_detected')   # a warning, not a finding
        self.assertEqual(self.check('r["close"]', extra='lag_close')['warnings'], [])
        self.assertEqual(self.check('r["close"]')['warnings'], [])

    @unittest.skipUnless(pandas, 'pandas not installed')
    def test_open_stamped_check_with_pandas(self):
        path = self.adapter('''
            import pandas as pd
            ROW_STAMP = "open"
            def load_data(path):
                return pd.read_csv(path, parse_dates=["timestamp"], index_col="timestamp")
            def compute_features(data):
                return pd.DataFrame({"now": data["close"], "before": data["close"].shift(1)})
        ''')
        result = fc.run_check(path, self.prices())
        self.assertEqual({f['column'] for f in result['row_stamp']['findings']}, {'now'})


class CustomModelTest(Base):
    def run_clean(self, extra, task='regression'):
        text = (EXAMPLES / 'clean_adapter.py').read_text().replace("TASK = 'regression'", f"TASK = '{task}'")
        return quietly(research.pipeline, self.write('mine.py', text + textwrap.dedent(extra)), STOCK, self.tmp / 'm')

    def test_your_own_fit_and_predict_are_used(self):
        run = self.run_clean("""
            def fit(X, y, config):
                return 0.25
            def predict(model, X):
                return [model] * len(X)
        """)
        experiment = run['experiment']
        self.assertEqual(experiment['model'], 'adapter fit()/predict()')
        self.assertGreater(experiment['holdout']['selected']['mae'], 0.2)
        self.assertLess(experiment['holdout']['baseline']['mae'], 0.1)

    def test_classification_reports_its_own_metrics(self):
        run = self.run_clean("""
            def target(data):
                close = [row['close'] for row in data]
                return [{'timestamp': row['timestamp'],
                         'target': float(close[i + 1] > close[i]) if i + 1 < len(close) else None}
                        for i, row in enumerate(data)]
        """, 'classification')
        holdout = run['experiment']['holdout']
        self.assertEqual(run['experiment']['primary_metric'], 'brier')
        self.assertEqual(set(holdout['selected']), {'brier', 'accuracy', 'balanced_accuracy'})
        self.assertEqual(holdout['baseline']['balanced_accuracy'], 0.5)


class Scripted:
    """No model. Records what it was shown."""
    live, model, name = False, None, 'Scripted stand-in (no AI)'

    def __init__(self, fail=None, budget=0.75):
        self.fail, self.seen, self.budget = fail, {}, Budget(budget)

    def ask(self, role, payload, schema):
        self.seen[role] = json.dumps(payload)
        if role == self.fail:
            raise AgentError('Provider error 529 (scripted failure).')
        usage = {'input_tokens': 0, 'output_tokens': 0, 'cost_usd': 0}
        if role == 'proposer':
            return {'observations': 'scripted', 'candidates': [
                {'name': 'a', 'alpha': 5, 'features': ['return_1'], 'train_window': 0, 'rationale': 'x'},
                {'name': 'bad', 'alpha': -1, 'features': [], 'train_window': 0, 'rationale': 'x'}]}, usage
        key = 'baseline.mean.rmse' if 'baseline.mean.rmse' in payload['evidence'] else 'check.changed_values'
        cite = payload['evidence'][key]
        return {'conclusion': 'scripted', 'claims': [
            {'claim': 'true', 'verdict': 'supported', 'evidence': [{'id': key, 'value': cite}]},
            {'claim': 'invented', 'verdict': 'supported', 'evidence': [{'id': key, 'value': cite * 2}]}]}, usage


class AgentTest(Base):
    def review(self, agents, adapter='clean_adapter.py'):
        research.check(EXAMPLES / adapter, STOCK, self.tmp / 'r')
        return quietly(research.review, self.tmp / 'r', agents)

    def test_proposals_are_validated_claims_verified_and_holdout_withheld(self):
        agents = Scripted()
        run = self.review(agents)
        self.assertEqual([r['name'] for r in run['experiment']['results']], ['baseline', 'a'])
        self.assertEqual(len(run['experiment']['rejected_proposals']), 1)
        claims = run['review']['steps'][2]['output']['claims']
        self.assertEqual([c['verified'] for c in claims], [True, False])
        scored = quietly(research.finalize, self.tmp / 'r')['experiment']['holdout']
        for shown in agents.seen.values():
            self.assertNotIn(scored['period']['start'], shown)
            self.assertNotIn(scored['period']['end'], shown)

    def test_a_failed_agent_is_shown_and_the_code_steps_still_run(self):
        run = self.review(Scripted(fail='proposer'))
        self.assertEqual(run['review']['status'], 'failed')
        self.assertEqual([s['status'] for s in run['review']['steps']], ['failed', 'completed', 'completed', 'completed'])
        self.assertEqual(run['experiment']['candidate_origin'], 'built-in defaults')

    def test_agents_cannot_run_experiments_on_flagged_features(self):
        run = self.review(Scripted(), 'flawed_adapter.py')
        self.assertIsNone(run['experiment'])
        self.assertEqual([s['status'] for s in run['review']['steps']], ['skipped', 'skipped', 'completed', 'completed'])

    def test_a_timeout_names_the_limit_that_applied_and_is_charged(self):
        import research_agents

        class Slow:
            def _request(self, params, cancel, deadline):
                raise AgentError('Timed out after 180 seconds.')

        agents = research_agents.ClaudeAgents.__new__(research_agents.ClaudeAgents)
        agents.provider, agents.budget = Slow(), Budget(1.0)
        with self.assertRaisesRegex(AgentError, f'after {research_agents.DEADLINE} seconds'):
            agents.ask('proposer', {}, research_agents.PROPOSAL_SCHEMA)
        self.assertGreater(agents.budget.spent, 0)

    def test_claim_needs_a_matching_citation(self):
        claims = verify_claims([{'evidence': []}, {'evidence': [{'id': 'x', 'value': 1}]}], {'y': 1})
        self.assertEqual([c['verified'] for c in claims], [False, False])

    def test_budget_refuses_before_sending(self):
        with self.assertRaises(AgentError):
            Budget(0.01).reserve(0.02)


class SampleRunTest(unittest.TestCase):
    def test_bundled_sample_runs_match_the_current_examples(self):
        for name, adapter in (('flawed', 'flawed_adapter.py'), ('reviewed', 'clean_adapter.py')):
            run = json.loads((EXAMPLES / f'sample-{name}-run.json').read_text())
            self.assertEqual(run['connect']['adapter_sha256'], fc.sha256_file(EXAMPLES / adapter))
            self.assertEqual(run['connect']['data_sha256'], fc.sha256_file(ROOT / run['connect']['data']))
            self.assertNotIn('/Users/', json.dumps(run))


if __name__ == '__main__':
    unittest.main()
