"""Write the SYNTHETIC price files used by the research examples. Deterministic.

Three differently shaped calendars: stock (weekday closes), crypto (every hour, all week)
and FX (weekday fixings). The engine knows nothing about any of them.
"""
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


def stamps(start, step, count, weekdays_only):
    t = start
    while count:
        if not weekdays_only or t.weekday() < 5:
            yield t
            count -= 1
        t += step


def write(name, times, price, volatility, seed):
    rng, previous, lines = random.Random(seed), 0.0, ['timestamp,close']
    for t in times:
        previous = 0.08 * previous + rng.gauss(0, volatility)   # weak autocorrelation, on purpose
        price *= math.exp(previous)
        lines.append(f'{t.isoformat()},{price:.6f}')
    (DATA / name).write_text('\n'.join(lines) + '\n')


def main():
    utc = timezone.utc
    write('synthetic_stock.csv', stamps(datetime(2023, 1, 3, 21, tzinfo=utc), timedelta(days=1), 600, True),
          100.0, 0.012, 1)
    write('synthetic_crypto.csv', stamps(datetime(2025, 3, 1, tzinfo=utc), timedelta(hours=1), 900, False),
          30000.0, 0.006, 2)
    write('synthetic_fx.csv', stamps(datetime(2023, 1, 3, 16, tzinfo=utc), timedelta(days=1), 600, True),
          1.08, 0.004, 3)
    # A separate series for agent runs, so its holdout has not been scored by the demo.
    write('synthetic_study.csv', stamps(datetime(2022, 1, 3, 21, tzinfo=utc), timedelta(days=1), 700, True),
          50.0, 0.011, 5)


if __name__ == '__main__':
    main()
