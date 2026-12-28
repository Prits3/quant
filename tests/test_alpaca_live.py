"""The recorder, with a fake clock and fake responses. No network."""
import csv
import io
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'integrations')]

import alpaca_live  # noqa: E402
from audit import audit  # noqa: E402


class Fake:
    def __init__(self, bars=True):
        self.time = datetime(2026, 1, 2, 10, 0, 1, tzinfo=timezone.utc)
        self.bars = bars

    def now(self):
        self.time += timedelta(milliseconds=10)
        return self.time

    def sleep(self, seconds):
        self.time += timedelta(seconds=seconds)

    def get(self, path, **params):
        if path == 'latest/quotes':
            return {'quotes': {s: {'t': self.time.strftime('%Y-%m-%dT%H:%M:%S.123456789Z'), 'ap': 2, 'bp': 1}
                               for s in alpaca_live.SYMBOLS}}
        opened = [datetime(2026, 1, 2, 10, m, tzinfo=timezone.utc) for m in range(8)]
        return {'bars': {s: [{'t': t.strftime('%Y-%m-%dT%H:%M:%SZ'), 'c': 3} for t in opened if t <= self.time]
                         for s in alpaca_live.SYMBOLS} if self.bars else {}}


def report(rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(alpaca_live.COLUMNS)
    writer.writerows(rows)
    return audit(out.getvalue())


class RecorderTest(unittest.TestCase):
    def run_fake(self, fake):
        return alpaca_live.collect(120, get=fake.get, now=fake.now, sleep=fake.sleep, say=lambda _: None)

    def test_quotes_in_hand_pass_and_unfinished_bars_are_late(self):
        live, backtest = self.run_fake(Fake())
        self.assertEqual(report(live)['outcome'], 'no_listed_issue')
        late = report(backtest)
        self.assertEqual(late['category_rows']['timing_violation'], late['rows'])

    def test_a_bar_never_seen_stays_unknown(self):
        _, backtest = self.run_fake(Fake(bars=False))
        self.assertEqual(report(backtest)['outcome'], 'insufficient_metadata')

    def test_failed_requests_record_nothing(self):
        fake = Fake()

        def down(*_, **__):
            raise OSError('offline')
        fake.get = down
        self.assertEqual(self.run_fake(fake), ([], []))


if __name__ == '__main__':
    unittest.main()
