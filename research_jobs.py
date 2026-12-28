"""Run research actions for the local app: registered projects only, one job at a time.

The browser names a project id and an action. It never supplies a path, a command or code.
Each job is a separate Python process (the interpreter the project was registered with) that
calls the functions in research.py, so a crashing or hanging adapter cannot take the app down.
"""
import json
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECTS = ROOT / 'asof_projects.json'
ACTIONS = ('check', 'experiment', 'review', 'finalize')
TIMEOUT = 600
_EXAMPLES = ROOT / 'examples' / 'research'
BUNDLED = {
    f'example-{kind}-{market}': {
        'name': f'Example: {kind} pipeline, synthetic {market}', 'adapter': str(_EXAMPLES / f'{kind}_adapter.py'),
        'data': str(_EXAMPLES / 'data' / f'synthetic_{market}.csv'), 'cwd': str(ROOT), 'bundled': True}
    for market in ('stock', 'crypto', 'fx') for kind in ('flawed', 'clean')}


class Refused(ValueError):
    """The action is not allowed now. The message says what to do."""


class Busy(Refused):
    pass


def read_registered(path=PROJECTS):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise Refused(f'{Path(path).name} is not readable JSON. Fix or delete it, then register again.') from None
    return data if isinstance(data, dict) else {}


def register(adapter, data, name=None, path=PROJECTS):
    """Called from the command line only. Remembers the files, this folder and this interpreter."""
    adapter, data = Path(adapter).resolve(), Path(data).resolve()
    for file in (adapter, data):
        if not file.is_file():
            raise Refused(f'File not found: {file.name}')
    name = name or adapter.stem
    ident = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40]
    if not ident or ident in BUNDLED:
        raise Refused('Choose another --name.')
    projects = read_registered(path)
    projects[ident] = {'name': name, 'adapter': str(adapter), 'data': str(data), 'cwd': os.getcwd(),
                       'python': sys.executable}
    Path(path).write_text(json.dumps(projects, indent=1) + '\n', encoding='utf-8')
    return ident


def unregister(ident, path=PROJECTS):
    projects = read_registered(path)
    if projects.pop(ident, None) is None:
        raise Refused(f'No registered project called {ident}.')
    Path(path).write_text(json.dumps(projects, indent=1) + '\n', encoding='utf-8')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Jobs:
    def __init__(self, agents=None, *, projects=PROJECTS, runs_dir=None, timeout=TIMEOUT, fail_once=None):
        """`agents` is the app's agent configuration: available, live, provider, budget_usd, reason."""
        self.agents = agents or {'available': False, 'live': False, 'reason': 'Agent review was not configured.'}
        self.projects_path, self.runs_dir, self.timeout = projects, runs_dir, timeout
        self.fail_once = fail_once
        self.latest, self.pending, self.lock = {}, queue.Queue(), threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()

    # ---- what exists -----------------------------------------------------
    def projects(self):
        found = dict(BUNDLED)
        found.update(read_registered(self.projects_path))
        return found

    def project(self, ident):
        project = self.projects().get(ident)
        if not project:
            raise Refused('Unknown project. Register it with: python3 research.py register --adapter A --data D')
        return project

    def folder(self, ident):
        base = Path(self.runs_dir) if self.runs_dir else Path(self.project(ident)['cwd']) / 'asof_runs'
        return base / f'app-{ident}'

    def listing(self):
        return [{'id': ident, 'name': p['name'], 'adapter': Path(p['adapter']).name, 'data': Path(p['data']).name,
                 'bundled': bool(p.get('bundled')), 'job': self.job(ident)} for ident, p in self.projects().items()]

    def job(self, ident):
        with self.lock:
            return json.loads(json.dumps(self.latest.get(ident)))

    def saved_run(self, ident):
        """The run on disk, and whether the adapter or data changed since its check."""
        from future_check import sha256_file
        project = self.project(ident)
        try:
            run = json.loads((self.folder(ident) / 'run.json').read_text(encoding='utf-8'))
            stale = any(sha256_file(project[key]) != run['connect'][key + '_sha256'] for key in ('adapter', 'data'))
        except (OSError, ValueError, KeyError, TypeError):
            return None, False
        return run, stale

    def state(self, ident):
        job = self.job(ident)                 # read the job first: a finished job implies a finished file
        run, stale = self.saved_run(ident)
        return {'run': run, 'stale': stale, 'job': job}

    # ---- starting ----------------------------------------------------------
    def eligible(self, ident, action, consent):
        if action not in ACTIONS:
            raise Refused('Unknown action.')
        if action == 'review':
            if not self.agents.get('available'):
                raise Refused(f"Agent review is off. {self.agents.get('reason') or ''}".strip())
            if self.agents.get('live') and consent is not True:
                raise Refused('Tick the consent box: a model review sends evidence to the provider and costs money.')
        if action == 'check':
            return
        run, stale = self.saved_run(ident)
        if not run or stale:
            raise Refused('Run the check first: there is none for the current adapter and data.')
        experiment = run.get('experiment')
        if experiment and experiment.get('holdout'):
            raise Refused('The holdout has been scored, so the configuration is frozen. Run the check again to start over.')
        if action in ('experiment', 'finalize') and run['check']['status'] != 'no_change_detected':
            raise Refused('Experiments are blocked until the check reports no change.')
        if action == 'finalize' and not experiment:
            raise Refused('Run the experiment before scoring the holdout.')

    def start(self, ident, action, consent=False):
        project = self.project(ident)
        with self.lock:
            current = self.latest.get(ident)
            if current and current['status'] in ('queued', 'running'):
                raise Busy(f"This project already has a {current['action']} {current['status']}. Wait for it to finish.")
            self.eligible(ident, action, consent)
            job = {'id': secrets.token_hex(8), 'project': ident, 'action': action, 'status': 'queued',
                   'queued': now(), 'started': None, 'finished': None, 'error': '',
                   'activity': [{'time': now(), 'message': f'{action} queued'}]}
            self.latest[ident] = job
            snapshot = json.loads(json.dumps(job))
        self.pending.put((job, project))
        return snapshot

    # ---- execution ---------------------------------------------------------
    def _note(self, job, message, **changes):
        with self.lock:
            job.update(changes)
            if message:
                job['activity'] = (job['activity'] + [{'time': now(), 'message': message}])[-50:]

    def _work(self):
        while True:
            job, project = self.pending.get()
            try:
                self._run(job, project)
            except Exception as exc:  # the queue must survive anything
                self._note(job, 'failed', status='failed', finished=now(),
                           error=f'The job could not be run ({type(exc).__name__}).')

    def _run(self, job, project):
        self._note(job, f"{job['action']} running", status='running', started=now())
        spec = {'action': job['action'], 'adapter': project['adapter'], 'data': project['data'], 'cwd': project['cwd'],
                'folder': str(self.folder(job['project']).resolve()), 'name': job['project'], 'timeout': self.timeout,
                'live': bool(self.agents.get('live')), 'budget': self.agents.get('budget_usd'), 'fail': None}
        if job['action'] == 'review':
            spec['fail'], self.fail_once = self.fail_once, None
        python = project.get('python') or sys.executable
        try:
            child = subprocess.Popen([python, str(ROOT / 'research_jobs.py')], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=ROOT,
                                     env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        except OSError:
            raise Refused('The interpreter this project was registered with is gone. Register it again.') from None
        timer = threading.Timer(self.timeout + 5, child.kill)
        timer.start()
        error, done = '', False
        try:
            child.stdin.write(json.dumps(spec))
            child.stdin.close()
            for line in child.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if 'activity' in message:
                    self._note(job, message['activity'])
                error = message.get('error', error)
                done = message.get('done', done)
            code = child.wait()
        finally:
            timer.cancel()
            child.stdout.close()
        if not done and not error:
            error = (f'Stopped after {self.timeout} seconds. Make compute_features faster or use less data.'
                     if code in (-signal.SIGKILL, -getattr(signal, 'SIGALRM', 14)) else
                     f'The worker stopped unexpectedly (exit {code}). Run the command shown to see why.')
        self._note(job, 'failed' if error else 'completed', status='failed' if error else 'completed',
                   error=error, finished=now())


# ---- worker process ------------------------------------------------------------------------
def worker():
    channel = os.fdopen(os.dup(1), 'w', buffering=1)
    os.dup2(2, 1)   # whatever the adapter prints goes nowhere near the protocol

    def send(**message):
        channel.write(json.dumps(message) + '\n')

    spec = json.load(sys.stdin)
    if hasattr(signal, 'alarm'):
        signal.alarm(max(1, int(spec['timeout'])))   # ends the job even if the app has gone
    import experiment as ex
    import future_check as fc
    import research
    from swarm import AgentError
    try:
        os.chdir(spec['cwd'])
        folder, action = os.path.relpath(spec['folder']), spec['action']
        if action == 'check':
            send(activity='Running the function on the full data and on truncated data')
            run = research.check(os.path.relpath(spec['adapter']), os.path.relpath(spec['data']), folder, spec['name'])
            send(activity=f"{research.STATUS_TEXT[run['check']['status']]}; "
                          f"{run['check']['findings_total']} changed values")
        elif action == 'experiment':
            send(activity='Training the baseline and candidates on development folds')
            run = research.run_experiment(folder)
            send(activity=run['experiment']['verdict'])
        elif action == 'finalize':
            send(activity='Scoring the frozen configuration on the holdout')
            run = research.finalize(folder)
            send(activity='Holdout result recorded')
        else:
            if spec['live']:
                agents = research.live_agents(spec['budget'])
            else:
                from research_agents import ScriptedAgents
                agents = ScriptedAgents(spec['budget'] or 1.0, spec['fail'])
            run = research.review(folder, agents, notify=lambda text: send(activity=text))
            failed = [f"{s['name']}: {s['error']}" for s in run['review']['steps'] if s['status'] == 'failed']
            if failed:
                return send(error='; '.join(failed) + ' The other steps were kept. Request the review again to retry.')
        send(done=True)
    except (fc.CheckError, ex.ExperimentError, AgentError) as exc:
        send(error=str(exc))
    except BaseException as exc:  # includes sys.exit() inside an adapter
        send(error=f'{type(exc).__name__}: {exc}'[:400])


if __name__ == '__main__':
    worker()
