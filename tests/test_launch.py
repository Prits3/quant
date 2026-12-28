"""The background launcher: one instance, clear status, and it only ever stops its own server."""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == 'nt', 'launch.py supports macOS and Linux')
class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]

    def tearDown(self):
        self.run_cli('stop')
        self.tmp.cleanup()

    def run_cli(self, *args):
        done = subprocess.run([sys.executable, str(ROOT / 'launch.py'), *args, '--port', str(self.port)],
                              capture_output=True, text=True, timeout=60,
                              env={**os.environ, 'ASOF_RUN_DIR': self.tmp.name})
        return done.returncode, done.stdout

    def test_start_twice_status_stop(self):
        code, first = self.run_cli('start')
        self.assertEqual(code, 0, first)
        pid = (Path(self.tmp.name) / 'asof.pid').read_text().split()[0]
        code, again = self.run_cli('start')
        self.assertEqual(code, 0)
        self.assertIn(f'already running (pid {pid})', again)
        self.assertEqual(self.run_cli('status')[0], 0)
        self.assertIn('stopped', self.run_cli('stop')[1])
        self.assertEqual(self.run_cli('status')[0], 3)

    def test_a_port_in_use_is_refused_and_a_stale_pid_is_never_killed(self):
        with socket.socket() as other:
            other.bind(('127.0.0.1', self.port))
            other.listen()
            code, out = self.run_cli('start')
            self.assertEqual(code, 1, out)
        (Path(self.tmp.name) / 'asof.pid').write_text(f'{os.getpid()} {self.port}\n')   # this test is not the server
        self.assertIn('not running', self.run_cli('stop')[1])


if __name__ == '__main__':
    unittest.main()
