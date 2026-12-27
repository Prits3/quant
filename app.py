"""Local-only UI. Run python3 app.py, then open http://127.0.0.1:8765."""
import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from audit import MAX_CSV_BYTES, SettingError, audit, findings_csv

ROOT = Path(__file__).resolve().parent
PORT = 8765
# JSON escaping makes the request somewhat larger than the CSV it carries.
MAX_BYTES = 2 * MAX_CSV_BYTES + 4096
FILES = {
    '/': ('index.html', 'text/html'),
    '/demo': ('examples/energy_features.csv', 'text/plain'),
    '/clean': ('examples/clean_features.csv', 'text/plain'),
    '/template': ('examples/template.csv', 'text/csv'),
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
        if self.path not in ('/audit', '/export-csv'):
            return self.fail(404, 'Not found')
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get('csv'), str):
                raise ValueError('Expected JSON with a CSV string.')
            report = audit(data['csv'], data.get('max_age_hours', 24), data.get('safety_seconds', 0),
                           str(data.get('dataset', ''))[:200])
            if self.path == '/audit':
                self.respond(200, json.dumps(report))
            else:  # Re-audits the same input, so nothing is cached between requests.
                self.respond(200, findings_csv(report), 'text/csv')
        except SettingError as exc:
            self.fail(400, str(exc), exc.field)
        except (ValueError, TypeError, RecursionError) as exc:
            self.fail(400, str(exc), 'file')
        except Exception as exc:  # Never drop the connection or echo uploaded values.
            print(f'Audit error: {type(exc).__name__}', file=sys.stderr)
            self.fail(500, 'The audit could not be completed.')

    def log_message(self, *_):
        pass  # Do not log uploaded feature values.


def make_server(port=PORT):
    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=PORT)
    args = p.parse_args()
    try:
        server = make_server(args.port)
    except (OSError, OverflowError) as exc:
        p.error(f'Cannot listen on port {args.port}: {exc}. Try --port with another number.')
    print(f'AsOf running at http://127.0.0.1:{server.server_address[1]} | Ctrl+C to stop', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
