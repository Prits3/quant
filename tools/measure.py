"""Controlled SYNTHETIC measurements: do findings match injected faults, and what does it cost to run?

    python3 tools/measure.py [decisions]
The faults are injected by this script, so it checks the engine against a known answer. It says nothing about how often
real pipelines have such faults, or whether their recorded timestamps are true.
"""
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asof_recorder import Recorder  # noqa: E402

FEATURES = ('price', 'volume', 'signal')
ZONES = [timezone(timedelta(hours=h)) for h in (-5, 0, 1, 5.5, 9)]


def controlled(decisions, seed=7):
    """Returns (expected, found, audit_seconds, rows). Each row is clean, at-the-cutoff (clean), late or unknown."""
    rng = random.Random(seed)
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    expected = {}
    with tempfile.TemporaryDirectory() as tmp:
        rec = Recorder(tmp, pipeline_id='measure', stage='backtest', run_id='m', keep_sources=False)
        row = 1
        for d in range(decisions):
            cutoff = start + timedelta(minutes=d)
            inputs = []
            for feature in FEATURES:
                row += 1
                case = rng.choices(('clean', 'boundary', 'late', 'unknown'), (90, 4, 3, 3))[0]
                arrived = {'clean': cutoff - timedelta(seconds=rng.uniform(0.001, 3600)), 'boundary': cutoff,
                           'late': cutoff + timedelta(microseconds=rng.randint(1, 10**8)), 'unknown': None}[case]
                if case == 'late':
                    expected[row] = 'FUTURE_DATA'
                if case == 'unknown':
                    expected[row] = 'UNKNOWN_AVAILABILITY'
                if arrived:
                    arrived = arrived.astimezone(rng.choice(ZONES))  # same instant, different offset
                inputs.append(rec.historical(feature, d, available_time=arrived, version=str(d)))
            rec.decide(f'ASSET{d % 50}', inputs, cutoff=cutoff.astimezone(rng.choice(ZONES)))
        began = time.perf_counter()
        report = rec.audit()
        seconds = time.perf_counter() - began
    found = {f['row']: f['issues'][0]['code'] for f in report['findings']}
    return expected, found, seconds, report['rows']


def live_cost(decisions=2000):
    """Milliseconds added per live decision with three inputs."""
    with tempfile.TemporaryDirectory() as tmp:
        rec = Recorder(tmp, pipeline_id='cost', run_id='c')
        began = time.perf_counter()
        for d in range(decisions):
            rec.decide('X', [rec.receive(f, {'n': d, 'f': f}) for f in FEATURES])
        return (time.perf_counter() - began) / decisions * 1000


def main():
    decisions = int(sys.argv[1]) if len(sys.argv) > 1 else 100000
    expected, found, seconds, rows = controlled(decisions)
    wrong = [r for r in found if expected.get(r) != found[r]]
    missed = [r for r in expected if r not in found]
    print(f'rows {rows:,}: injected faults {len(expected):,}, reported {len(found):,}, '
          f'false findings {len(wrong)}, missed {len(missed)}')
    print(f'audit, report, findings CSV and memo: {seconds:.2f} s')
    print(f'recording overhead: {live_cost():.2f} ms per decision (3 inputs, source copies on)')
    return 1 if wrong or missed else 0


if __name__ == '__main__':
    raise SystemExit(main())
