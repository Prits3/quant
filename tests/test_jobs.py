"""The app's research jobs: registered projects only, real worker processes, no model calls."""
import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import research_jobs as jobs  # noqa: E402
from swarm import FixtureProvider, RunManager  # noqa: E402

CLEAN, FLAWED = 'example-clean-stock', 'example-flawed-stock'
SCRIPTED = {'available': True, 'live': False, 'provider': 'Scripted fixture (no AI)', 'budget_usd': 1.0, 'reason': ''}


class JobsBase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def manager(self, agents=SCRIPTED, **options):
        return jobs.Jobs(agents, projects=self.tmp / 'projects.json', runs_dir=self.tmp / 'runs', **options)

    def finish(self, manager, ident, action, **options):
        manager.start(ident, action, **options)
        return self.wait(manager, ident)

    def wait(self, manager, ident):
        for _ in range(600):
            job = manager.job(ident)
            if job['status'] in ('completed', 'failed'):
                return job
            time.sleep(0.05)
        self.fail('job did not finish')

    def project(self, body, name='mine'):
        adapter = self.tmp / f'{name}.py'
        adapter.write_text('ATOL, RTOL = 1e-9, 1e-9\n' + body)
        data = self.tmp / 'data.csv'
        data.write_text((ROOT / 'examples' / 'research' / 'data' / 'synthetic_stock.csv').read_text())
        return jobs.register(adapter, data, name, self.tmp / 'projects.json')


class JourneyTest(JobsBase):
    def test_clean_project_goes_from_check_to_holdout(self):
        manager = self.manager()
        for action in ('experiment', 'finalize', 'review'):
            with self.assertRaises(jobs.Refused):
                manager.start(CLEAN, action)
        self.assertEqual(self.finish(manager, CLEAN, 'check')['status'], 'completed')
        with self.assertRaisesRegex(jobs.Refused, 'experiment before'):
            manager.start(CLEAN, 'finalize')
        self.assertEqual(self.finish(manager, CLEAN, 'experiment')['status'], 'completed')
        review = self.finish(manager, CLEAN, 'review')
        self.assertEqual(review['status'], 'completed', review['error'])
        self.assertIn('Independent reviewer (LLM agent) running', [a['message'] for a in review['activity']])
        self.assertEqual(self.finish(manager, CLEAN, 'finalize')['status'], 'completed')
        run = manager.state(CLEAN)['run']
        self.assertEqual(run['review']['provider'], 'Scripted fixture (no AI)')
        self.assertIsNotNone(run['experiment']['holdout'])
        self.assertTrue((self.tmp / 'runs' / f'app-{CLEAN}' / 'report.md').is_file())
        for action in ('experiment', 'review', 'finalize'):
            with self.assertRaisesRegex(jobs.Refused, 'frozen'):
                manager.start(CLEAN, action)

    def test_flagged_project_cannot_start_an_experiment(self):
        manager = self.manager()
        self.finish(manager, FLAWED, 'check')
        self.assertEqual(manager.state(FLAWED)['run']['check']['status'], 'potential_dependency')
        for action in ('experiment', 'finalize'):
            with self.assertRaisesRegex(jobs.Refused, 'blocked'):
                manager.start(FLAWED, action)

    def test_duplicates_are_refused_and_other_projects_queue(self):
        ident = self.project('import time\ndef compute_features(data):\n    time.sleep(0.3)\n    return []\n')
        manager = self.manager()
        manager.start(ident, 'check')
        with self.assertRaises(jobs.Busy):
            manager.start(ident, 'check')
        self.assertEqual(manager.start(CLEAN, 'check')['status'], 'queued')
        time.sleep(0.2)
        self.assertEqual((manager.job(ident)['status'], manager.job(CLEAN)['status']), ('running', 'queued'))
        self.assertEqual(self.wait(manager, CLEAN)['status'], 'completed')

    def test_failures_say_what_happened_and_the_queue_survives(self):
        manager = self.manager(timeout=2)
        cases = {'raises': ('def compute_features(data):\n    raise KeyError("close_price")\n', 'close_price'),
                 'exits': ('def compute_features(data):\n    raise SystemExit(3)\n', 'SystemExit'),
                 'dies': ('import os\ndef compute_features(data):\n    os._exit(7)\n', 'exit 7'),
                 'hangs': ('import time\ndef compute_features(data):\n    time.sleep(60)\n', 'Stopped after 2 seconds')}
        for name, (body, expected) in cases.items():
            with self.subTest(name):
                job = self.finish(manager, self.project(body, name), 'check')
                self.assertEqual(job['status'], 'failed')
                self.assertIn(expected, job['error'])
        noisy = self.project('def compute_features(data):\n    print(\'{"done": true}\')\n    raise ValueError("x")\n',
                             'noisy')
        self.assertEqual(self.finish(manager, noisy, 'check')['status'], 'failed')
        self.assertEqual(self.finish(manager, CLEAN, 'check')['status'], 'completed')

    def test_a_changed_adapter_makes_the_run_stale(self):
        ident = self.project('def compute_features(data):\n    return [{"timestamp": r["timestamp"], "f": r["close"]} '
                             'for r in data]\n')
        manager = self.manager()
        self.finish(manager, ident, 'check')
        (self.tmp / 'mine.py').write_text((self.tmp / 'mine.py').read_text() + '# changed\n')
        self.assertTrue(manager.state(ident)['stale'])
        with self.assertRaisesRegex(jobs.Refused, 'Run the check first'):
            manager.start(ident, 'experiment')

    def test_scripted_agent_failure_is_reported_and_retry_works(self):
        manager = self.manager(fail_once='proposer')
        self.finish(manager, CLEAN, 'check')
        failed = self.finish(manager, CLEAN, 'review')
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('Research proposer', failed['error'])
        self.assertEqual(self.finish(manager, CLEAN, 'review')['status'], 'completed')

    def test_review_needs_availability_and_consent(self):
        with self.assertRaisesRegex(jobs.Refused, 'off'):
            self.manager(agents=None).start(CLEAN, 'review', True)
        live = self.manager(agents={**SCRIPTED, 'live': True})
        with self.assertRaisesRegex(jobs.Refused, 'consent'):
            live.start(CLEAN, 'review', 'yes')


class EndpointTest(JobsBase):
    def setUp(self):
        super().setUp()
        self.server = app.make_server(0, RunManager(FixtureProvider()), self.manager())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, **headers):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=10)
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        text = response.read().decode()
        conn.close()
        return response.status, json.loads(text)

    def post(self, body, content_type='application/json', **headers):
        return self.request('POST', '/research/jobs', json.dumps(body), **{'Content-Type': content_type}, **headers)

    def test_only_a_project_id_and_action_are_accepted(self):
        status, body = self.request('GET', '/research/projects')
        self.assertEqual((status, len(body['projects'])), (200, 6))
        self.assertNotIn(str(ROOT), json.dumps(body))
        ok = {'project': CLEAN, 'action': 'check'}
        for body in ({**ok, 'adapter': '/tmp/x.py'}, {**ok, 'project': '../../x'}, {**ok, 'action': 'register'},
                     {'project': CLEAN}, [ok]):
            self.assertEqual(self.post(body)[0], 400, body)
        self.assertEqual(self.post(ok, 'text/plain')[0], 415)
        self.assertEqual(self.post(ok, Origin='http://evil.example')[0], 403)
        self.assertEqual(self.request('GET', '/research/projects', Host='evil.example')[0], 403)
        self.assertEqual(self.request('GET', '/research/projects/nope')[0], 404)
        self.assertIsNone(self.server.jobs.job(CLEAN))
        self.assertEqual(self.post(ok)[0], 200)
        self.assertEqual(self.post(ok)[0], 409)
        self.assertEqual(self.wait(self.server.jobs, CLEAN)['status'], 'completed')
        state = self.request('GET', f'/research/projects/{CLEAN}')[1]
        self.assertEqual(state['run']['check']['status'], 'no_change_detected')


if __name__ == '__main__':
    unittest.main()
