"""Start, stop and check quant as a background program that outlives the terminal (macOS and Linux).

    python3 launch.py start     # serves http://127.0.0.1:8765; does nothing if already running
    python3 launch.py status
    python3 launch.py stop

It does not restart after a reboot: run start again. Logs and the process id are kept in .run/.
"""
import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = Path(os.environ.get('ASOF_RUN_DIR') or ROOT / '.run')
PIDFILE, LOG = RUN / 'asof.pid', RUN / 'asof.log'
APP = ROOT / 'app.py'


def running():
    """(pid, port) of OUR server, or None. A recycled pid running something else does not count."""
    try:
        pid, port = map(int, PIDFILE.read_text().split())
    except (OSError, ValueError):
        return None
    command = subprocess.run(['ps', '-p', str(pid), '-o', 'command='], capture_output=True, text=True).stdout
    return (pid, port) if str(APP) in command else None


def listening(port):
    with socket.socket() as s:
        return s.connect_ex(('127.0.0.1', port)) == 0


def start(port):
    if found := running():
        print(f'quant is already running (pid {found[0]}): http://127.0.0.1:{found[1]}')
        return 0
    if listening(port):
        print(f'Port {port} is used by another program. Use --port, or stop that program.')
        return 1
    RUN.mkdir(exist_ok=True)
    venv = ROOT / '.venv' / 'bin' / 'python'  # has the optional agent packages, if they were installed
    with LOG.open('ab') as log:
        child = subprocess.Popen([str(venv if venv.exists() else sys.executable), '-u', str(APP), '--port', str(port)],
                                 cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                                 env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    PIDFILE.write_text(f'{child.pid} {port}\n')
    for _ in range(50):
        if child.poll() is not None:
            break
        if listening(port):
            print(f'quant started (pid {child.pid}): http://127.0.0.1:{port}\nStop it with: python3 launch.py stop')
            return 0
        time.sleep(0.2)
    print(f'quant did not start. See {LOG}')
    return 1


def stop():
    found = running()
    if not found:
        print('quant is not running.')
    else:
        os.kill(found[0], signal.SIGTERM)
        for _ in range(50):
            if not running():
                break
            time.sleep(0.1)
        print(f'quant stopped (pid {found[0]}).')
    PIDFILE.unlink(missing_ok=True)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('start', 'stop', 'status'))
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args(argv)
    if args.command == 'start':
        return start(args.port)
    if args.command == 'stop':
        return stop()
    found = running()
    print(f'running (pid {found[0]}): http://127.0.0.1:{found[1]}' if found else 'not running')
    return 0 if found else 3


if __name__ == '__main__':
    raise SystemExit(main())
