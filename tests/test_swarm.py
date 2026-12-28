"""Agent review tests. No model, network or third-party package is used."""
import http.client
import json
import threading
import time
import types
import unittest
from pathlib import Path

import app
import swarm
from swarm import AgentError, Budget, FixtureProvider, LiveProvider, Run, RunManager, Toolbox

ROOT = Path(__file__).resolve().parents[1]
HEADER = 'decision_id,asset,feature,decision_time,available_time\n'


def example(name):
    return (ROOT / 'examples' / name).read_text(encoding='utf-8')


def finished(provider, text=None, **kwargs):
    run = Run(provider, text or example('energy_features.csv'), **kwargs)
    run.start()
    run.thread.join(10)
    return run


def statuses(run):
    return {k: a['status'] for k, a in run.snapshot()['agents'].items()}


class OrchestrationTest(unittest.TestCase):
    def test_deliberate_leakage_is_confirmed_by_the_engine_and_reviewed(self):
        run = finished(FixtureProvider())
        final = run.snapshot()['final']
        self.assertEqual(run.status, 'completed')
        self.assertEqual(set(statuses(run).values()), {'completed'})
        self.assertEqual(final['counts'], {'confirmed': 1, 'possible': 2, 'unknown': 1})
        self.assertEqual(final['findings'][0]['codes'], ['FUTURE_DATA'])
        self.assertTrue(all(c['review']['verdict'] == 'supported' for c in final['claims']))
        self.assertIn('of 8 rows', final['coverage'])

    def test_reviewer_starts_only_after_every_specialist_finished(self):
        events = finished(FixtureProvider(delay=0.05)).events
        start = next(e['seq'] for e in events if e['agent'] == 'reviewer' and e['message'] == 'Started')
        done = [e['seq'] for e in events if e['agent'] in swarm.SPECIALISTS and e['kind'] == 'finding']
        self.assertEqual(len(done), 3)
        self.assertLess(max(done), start)

    def test_specialists_run_concurrently(self):
        meet = threading.Barrier(3, timeout=5)

        class Meeting(FixtureProvider):
            def run(self, agent, *args):
                if agent in swarm.SPECIALISTS:
                    meet.wait()     # breaks unless all three are running at once
                return super().run(agent, *args)

        self.assertEqual(finished(Meeting()).status, 'completed')

    def test_clean_data_skips_the_reviewer(self):
        run = finished(FixtureProvider(), example('clean_features.csv'))
        self.assertEqual(statuses(run)['reviewer'], 'skipped')
        self.assertEqual(run.final['findings'], [])
        self.assertEqual(run.status, 'completed')

    def test_missing_metadata_stays_unknown_even_if_an_agent_says_confirmed(self):
        run = finished(FixtureProvider(overclaim=False), HEADER + 'd1,A,f,2026-01-02T10:00:00Z,\n')
        self.assertEqual(run.final['counts'], {'confirmed': 0, 'possible': 0, 'unknown': 1})

        class Sure(FixtureProvider):
            def run(self, agent, *args):
                output, usage = super().run(agent, *args)
                for claim in output.get('claims', []):
                    claim['status'] = 'confirmed'
                return output, usage

        run = finished(Sure(), HEADER + 'd1,A,f,2026-01-02T10:00:00Z,\n')
        claim = run.final['claims'][0]
        self.assertEqual((claim['status'], claim['proposed_status']), ('unknown', 'confirmed'))
        self.assertEqual(run.final['findings'][0]['engine_status'], 'unknown')

    def test_fabricated_evidence_is_unsupported_despite_agreement(self):
        run = finished(FixtureProvider(overclaim=True))
        self.assertTrue(run.final['claims'])
        for claim in run.final['claims']:
            self.assertEqual((claim['status'], claim['citations_verified']), ('unsupported', False))
            self.assertEqual(claim['review']['verdict'], 'supported')   # agreement changes nothing
        self.assertEqual(run.final['counts']['confirmed'], 1)

    def test_disagreement_is_shown_and_cannot_change_the_engine_result(self):
        run = finished(FixtureProvider(disagree=True))
        disputed = [f for f in run.final['findings'] if f['disputed']]
        self.assertEqual([f['engine_status'] for f in disputed], ['confirmed'])

    def test_provider_failure_keeps_other_work_and_retry_completes(self):
        run = finished(FixtureProvider(fail_once={'leakage'}))
        self.assertEqual((run.status, statuses(run)['leakage']), ('incomplete', 'failed'))
        self.assertEqual(statuses(run)['reviewer'], 'completed')
        self.assertIn('incomplete', run.final['headline'])
        kept = run.agents['inspector']['claims']
        run.retry()
        run.thread.join(10)
        self.assertEqual(run.status, 'completed')
        self.assertEqual(run.agents['inspector']['claims'], kept)

    def test_cancel_stops_agents_and_retry_is_possible(self):
        run = Run(FixtureProvider(delay=30), example('energy_features.csv'))
        run.start()
        run.cancel()
        run.thread.join(5)
        self.assertFalse(run.thread.is_alive())
        self.assertEqual(run.status, 'cancelled')
        self.assertEqual(statuses(run)['reviewer'], 'cancelled')
        run.provider.delay = 0
        run.retry()
        run.thread.join(10)
        self.assertEqual(run.status, 'completed')

    def test_only_one_run_at_a_time(self):
        manager = RunManager(FixtureProvider(delay=30))
        run = manager.start(example('energy_features.csv'), 24, 0, 'a')
        with self.assertRaisesRegex(ValueError, 'in progress'):
            manager.start(example('energy_features.csv'), 24, 0, 'b')
        run.cancel()
        run.thread.join(5)

    def test_events_hold_no_cell_values_and_report_escapes_text(self):
        text = HEADER + 'd1,SECRET_ASSET,<script>x</script>,2026-01-02T10:00:00Z,2026-01-02T12:00:00Z\n'
        run = finished(FixtureProvider(), text, dataset='<img>.csv')
        self.assertNotIn('SECRET_ASSET', json.dumps(run.events))
        markdown = run.markdown()
        self.assertIn('SCRIPTED FIXTURE', markdown)
        self.assertNotIn('<img>', markdown)


class ToolTest(unittest.TestCase):
    def setUp(self):
        rows = {n: {'decision_id': f'd{n}', 'asset': 'A', 'secret': 'no', 'value': 'x' * 500} for n in range(2, 202)}
        self.box = Toolbox(rows, ['decision_id', 'asset', 'secret', 'value'])

    def test_only_allowed_columns_and_bounded_rows_are_shared(self):
        result, line = self.box.call('get_rows', {'rows': list(range(2, 202))})
        self.assertEqual(len(result), swarm.MAX_ROWS_PER_CALL)
        self.assertEqual(set(result[0]), {'row', 'decision_id', 'asset', 'value'})
        self.assertEqual(len(result[0]['value']), swarm.MAX_CELL)
        for start in range(2, 202, 20):
            self.box.call('get_rows', {'rows': list(range(start, start + 20))})
        self.assertEqual(len(self.box.shared), swarm.MAX_ROWS_SHARED)

    def test_invalid_tool_input_is_rejected(self):
        for name, args in [('get_rows', {'rows': ['2']}), ('find_rows', {'column': 'secret', 'value': 'no'}),
                           ('shell', {}), ('get_rows', [2])]:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                self.box.call(name, args)


def fake_provider(responses):
    """LiveProvider with a fake SDK client, to exercise the tool loop, budget and errors."""
    class StatusError(Exception):
        status_code = 529

    class Timeout(Exception):
        pass

    class Connection(Exception):
        pass

    requests = []

    class Stream:
        def __init__(self, item):
            self.item = item

        def __enter__(self):
            if self.item == 'error':
                raise StatusError('body with SECRET')
            return self

        def __exit__(self, *_):
            return False

        def __iter__(self):
            return iter([None])

        def get_final_message(self):
            return self.item

    def stream(**request):
        requests.append(request)
        return Stream(responses.pop(0))

    provider = LiveProvider.__new__(LiveProvider)
    provider.anthropic = types.SimpleNamespace(APIStatusError=StatusError, APITimeoutError=Timeout,
                                               APIConnectionError=Connection)
    provider.client = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(stream=stream)))
    return provider, requests


def message(stop, *blocks):
    usage = types.SimpleNamespace(input_tokens=1000, output_tokens=100, iterations=None)
    return types.SimpleNamespace(stop_reason=stop, content=list(blocks), usage=usage)


class LiveLoopTest(unittest.TestCase):
    def call(self, provider, budget=None):
        box = Toolbox({2: {'asset': 'A'}}, ['asset'])
        return provider.run('inspector', '{}', {}, box, threading.Event(), lambda *a: None, budget or Budget(1))

    def test_tool_loop_returns_structured_output_and_real_cost(self):
        tool = types.SimpleNamespace(type='tool_use', id='t1', name='get_rows', input={'rows': [2]})
        text = types.SimpleNamespace(type='text', text='{"summary": "ok"}')
        provider, requests = fake_provider([message('tool_use', tool), message('end_turn', text)])
        budget = Budget(1)
        output, usage = self.call(provider, budget)
        self.assertEqual(output, {'summary': 'ok'})
        self.assertAlmostEqual(budget.spent, 2 * (1000 * 4 + 100 * 20) / 1e6)
        self.assertEqual((usage['tool_calls'], budget.reserved), (1, 0))
        self.assertEqual(requests[0]['model'], swarm.MODEL)
        self.assertIn('"asset": "A"', requests[1]['messages'][-1]['content'][0]['content'])

    def test_budget_refuses_before_sending(self):
        provider, requests = fake_provider([])
        with self.assertRaisesRegex(AgentError, 'budget'):
            self.call(provider, Budget(0.01))
        self.assertEqual(requests, [])

    def test_provider_errors_are_safe_to_show(self):
        provider, _ = fake_provider(['error'])
        with self.assertRaises(AgentError) as caught:
            self.call(provider)
        self.assertIn('529', str(caught.exception))
        self.assertNotIn('SECRET', str(caught.exception))

    def test_cancel_does_not_wait_for_a_silent_model(self):
        release, cancel = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        class Silent:
            def __enter__(self):
                release.wait(30)        # the provider says nothing
                raise OSError('closed')

            def __exit__(self, *_):
                return False

        provider, _ = fake_provider([])
        provider.client.beta.messages.stream = lambda **_: Silent()
        threading.Timer(0.2, cancel.set).start()
        budget, started = Budget(1), time.monotonic()
        with self.assertRaises(swarm.Cancelled):
            provider.run('inspector', '{}', {}, Toolbox({}, []), cancel, lambda *a: None, budget)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(budget.reserved, 0)
        self.assertGreater(budget.spent, 0)     # charged at the worst case, never under-counted

    def test_refusal_or_truncation_is_a_failure(self):
        for stop in ['refusal', 'max_tokens', 'schema_enforcement_failed']:
            provider, _ = fake_provider([message(stop)])
            with self.subTest(stop=stop), self.assertRaisesRegex(AgentError, stop):
                self.call(provider)


class AgentHttpTest(unittest.TestCase):
    def serve(self, manager):
        server = app.make_server(0, manager)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(method, path, body=None, content_type='application/json', **headers):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=10)
            conn.request(method, path, body, {'Content-Type': content_type, **headers})
            response = conn.getresponse()
            data = response.read().decode('utf-8')
            conn.close()
            return response.status, data
        return server, request

    def test_run_status_and_exports(self):
        manager = RunManager(FixtureProvider())
        _, request = self.serve(manager)
        status, body = request('POST', '/agents/runs', json.dumps({'csv': example('energy_features.csv')}))
        self.assertEqual(status, 200)
        run_id = json.loads(body)['id']
        manager.runs[run_id].thread.join(10)
        self.assertEqual(json.loads(request('GET', f'/agents/runs/{run_id}')[1])['status'], 'completed')
        self.assertIn('engine_report', request('GET', f'/agents/runs/{run_id}/report.json')[1])
        self.assertIn('# quant audit report', request('GET', f'/agents/runs/{run_id}/report.md')[1])
        self.assertEqual(request('GET', '/agents/runs/nope')[0], 404)

    def test_live_runs_need_consent_json_and_local_origin(self):
        class Paid(FixtureProvider):
            live = True

        manager = RunManager(Paid())
        _, request = self.serve(manager)
        body = json.dumps({'csv': example('energy_features.csv')})
        self.assertIn('Consent', request('POST', '/agents/runs', body)[1])
        self.assertEqual(request('POST', '/agents/runs', body, content_type='text/plain')[0], 415)
        self.assertEqual(request('POST', '/agents/runs', body, Origin='https://example.com')[0], 403)
        self.assertEqual(manager.runs, {})

    def test_unconfigured_provider_is_explained_and_audit_still_works(self):
        _, request = self.serve(RunManager(unavailable='No working model credential.'))
        self.assertFalse(json.loads(request('GET', '/agents/config')[1])['available'])
        body = json.dumps({'csv': example('energy_features.csv'), 'consent': True})
        self.assertEqual(request('POST', '/agents/runs', body)[0], 400)
        self.assertEqual(request('POST', '/audit', body)[0], 200)


if __name__ == '__main__':
    unittest.main()
