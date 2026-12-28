"""Local-only UI. Run python3 app.py, then open http://127.0.0.1:8765."""
import argparse
import json
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from audit import MAX_CSV_BYTES, SettingError, audit, findings_csv
from memo import build_memo
from research_jobs import PROJECTS, Busy, Jobs, Refused
from swarm import BUDGET_USD, FixtureProvider, RunManager

ROOT = Path(__file__).resolve().parent
PORT = 8765
# JSON escaping makes the request somewhat larger than the CSV it carries.
MAX_BYTES = 2 * MAX_CSV_BYTES + 4096
FILES = {
    '/': ('index.html', 'text/html'),
    '/demo': ('examples/energy_features.csv', 'text/plain'),
    '/clean': ('examples/clean_features.csv', 'text/plain'),
    '/template': ('examples/template.csv', 'text/csv'),
    '/research/flawed': ('examples/research/sample-flawed-run.json', 'application/json'),
    '/research/reviewed': ('examples/research/sample-reviewed-run.json', 'application/json'),
}


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def respond(self, code, body, content_type='application/json'):
        payload = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def fail(self, code, message, field=None):
        self.respond(code, json.dumps({'error': message, 'field': field}))

    def local_request(self):
        """Reject other hostnames (DNS rebinding) and cross-origin browser calls."""
        port = self.server.server_address[1]
        hosts = (f'127.0.0.1:{port}', f'localhost:{port}')
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in hosts and (origin is None or origin in [f'http://{h}' for h in hosts])

    def do_GET(self):
        if not self.local_request():
            return self.fail(403, 'Host or origin rejected')
        if self.path == '/agents/config':
            return self.respond(200, json.dumps(self.server.agents.config()))
        if self.path.startswith('/agents/runs/'):
            return self.agent_get()
        if self.path == '/research/projects' or self.path.startswith('/research/projects/'):
            return self.research_get()
        if self.path not in FILES:
            return self.fail(404, 'Not found')
        name, content_type = FILES[self.path]
        try:
            body = (ROOT / name).read_text(encoding='utf-8')
        except OSError:
            return self.fail(500, f'Missing project file: {name}')
        self.respond(200, body, content_type)

    def do_POST(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return self.fail(400, 'Invalid Content-Length')
        if size > MAX_BYTES:
            # Drain moderately oversized bodies so the browser receives the message.
            remaining = size if size <= 2 * MAX_BYTES else 0
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
            return self.fail(413, f'Upload is too large; the CSV limit is {MAX_CSV_BYTES // (1024 * 1024)} MB.', 'file')
        if size <= 0:
            return self.fail(400, 'Empty request.')
        body = self.rfile.read(size)
        if not self.local_request():
            return self.fail(403, 'Origin rejected')
        if self.path.startswith('/agents/runs'):
            return self.agent_post(body)
        if self.path == '/research/jobs':
            return self.research_post(body)
        if self.path not in ('/audit', '/export-csv', '/memo'):
            return self.fail(404, 'Not found')
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get('csv'), str):
                raise ValueError('Expected JSON with a CSV string.')
            report = audit(data['csv'], data.get('max_age_hours', 24), data.get('safety_seconds', 0),
                           str(data.get('dataset', ''))[:200])
            if self.path == '/audit':
                self.respond(200, json.dumps(report))
            elif self.path == '/memo':
                self.respond(200, build_memo(report, data['csv'], date.today().isoformat()), 'text/html')
            else:  # Re-audits the same input, so nothing is cached between requests.
                self.respond(200, findings_csv(report), 'text/csv')
        except SettingError as exc:
            self.fail(400, str(exc), exc.field)
        except (ValueError, TypeError, RecursionError) as exc:
            self.fail(400, str(exc), 'file')
        except Exception as exc:  # Never drop the connection or echo uploaded values.
            print(f'Audit error: {type(exc).__name__}', file=sys.stderr)
            self.fail(500, 'The audit could not be completed.')

    def research_get(self):
        try:
            if self.path == '/research/projects':
                body = {'projects': self.server.jobs.listing(), 'agents': self.server.jobs.agents}
            else:
                body = self.server.jobs.state(self.path.rsplit('/', 1)[1])
            self.respond(200, json.dumps(body))
        except Refused as exc:
            self.fail(404, str(exc))

    def research_post(self, body):
        # A JSON content type forces a preflight, so another website cannot run anything.
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self.fail(415, 'Send JSON.')
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or set(data) - {'project', 'action', 'consent'} \
                    or not isinstance(data.get('project'), str) or not isinstance(data.get('action'), str):
                raise Refused('Send a project id and an action only.')
            job = self.server.jobs.start(data['project'], data['action'], data.get('consent', False))
            self.respond(200, json.dumps(job))
        except Busy as exc:
            self.fail(409, str(exc))
        except (ValueError, RecursionError) as exc:
            self.fail(400, str(exc))
        except Exception as exc:
            print(f'Research job error: {type(exc).__name__}', file=sys.stderr)
            self.fail(500, 'The job could not be started.')

    def agent_run(self):
        parts = self.path.split('/')  # ['', 'agents', 'runs', id, action]
        run = self.server.agents.runs.get(parts[3]) if len(parts) > 3 else None
        return run, parts[4] if len(parts) > 4 else ''

    def agent_get(self):
        run, action = self.agent_run()
        if run and action == '':
            return self.respond(200, json.dumps(run.snapshot()))
        if run and action == 'report.json':
            return self.respond(200, json.dumps(run.export(), indent=2))
        if run and action == 'report.md':
            return self.respond(200, run.markdown(), 'text/markdown')
        self.fail(404, 'Run not found. It may have been cleared when the app restarted.')

    def agent_post(self, body):
        # A JSON content type forces a preflight, so another website cannot start a paid run.
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self.fail(415, 'Send JSON.')
        try:
            if self.path == '/agents/runs':
                data = json.loads(body)
                if not isinstance(data, dict) or not isinstance(data.get('csv'), str):
                    raise ValueError('Expected JSON with a CSV string.')
                if self.server.agents.config()['live'] and data.get('consent') is not True:
                    raise ValueError('Consent to send excerpts to the model provider is required.')
                run = self.server.agents.start(data['csv'], data.get('max_age_hours', 24),
                                               data.get('safety_seconds', 0), str(data.get('dataset', ''))[:200])
                return self.respond(200, json.dumps(run.snapshot()))
            run, action = self.agent_run()
            if run and action == 'cancel':
                run.cancel()
            elif run and action == 'retry':
                self.server.agents.retry(run)
            else:
                return self.fail(404, 'Run not found.')
            self.respond(200, json.dumps(run.snapshot()))
        except (ValueError, TypeError, RecursionError) as exc:
            self.fail(400, str(exc))
        except Exception as exc:
            print(f'Agent run error: {type(exc).__name__}', file=sys.stderr)
            self.fail(500, 'The agent run could not be started.')

    def log_message(self, *_):
        pass  # Do not log uploaded feature values.


def make_server(port=PORT, agents=None, jobs=None):
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.agents = agents or RunManager(unavailable='Agent review was not configured for this server.')
    server.jobs = jobs or Jobs(server.agents.config())
    return server


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=PORT)
    p.add_argument('--agent-budget', type=float, default=BUDGET_USD, help='USD cap per agent run (default: 1.00)')
    p.add_argument('--fixture-agents', action='store_true',
                   help='SCRIPTED agents with no AI, for demonstrations and tests')
    p.add_argument('--fixture-fail-once', choices=['inspector', 'availability', 'leakage', 'proposer'], help=argparse.SUPPRESS)
    p.add_argument('--runs-dir', help='where the app writes research runs (default: asof_runs in each project folder)')
    p.add_argument('--projects-file', help='list of registered research projects (default: asof_projects.json)')
    args = p.parse_args()
    if not 0 < args.agent_budget <= 20:
        p.error('--agent-budget must be above 0 and at most 20.')
    agents = (RunManager(FixtureProvider(delay=1.0, fail_once=filter(None, [args.fixture_fail_once])), budget=args.agent_budget) if args.fixture_agents
              else RunManager.live(args.agent_budget))
    jobs = Jobs(agents.config(), projects=args.projects_file or PROJECTS, runs_dir=args.runs_dir,
                fail_once='proposer' if args.fixture_agents and args.fixture_fail_once == 'proposer' else None)
    try:
        server = make_server(args.port, agents, jobs)
    except (OSError, OverflowError) as exc:
        p.error(f'Cannot listen on port {args.port}: {exc}. Try --port with another number.')
    print(f'quant running at http://127.0.0.1:{server.server_address[1]} | Ctrl+C to stop', flush=True)
    state = agents.config()
    print(f"Agent review: {state['provider'] + (' ' + state['model'] if state['model'] else '') if state['available'] else 'off. ' + state['reason']}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
