"""Record Alpaca's public crypto prices as they arrive, then write two CSV files to audit.

    python3 integrations/alpaca_live.py --minutes 5

No API key, no account and no orders. The arrival times are observed on this computer. The
"decisions" are stand-ins made by this script every 30 seconds; no model is involved.

  *-live.csv      the newest quote actually in hand at each decision
  *-backtest.csv  the shortcut a backtest often takes: the one-minute bar stamped with the
                  decision's minute, which is not complete until that minute ends
"""
import argparse
import csv
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = 'https://data.alpaca.markets/v1beta3/crypto/us'
SYMBOLS = ('BTC/USD', 'ETH/USD')
COLUMNS = ('decision_id', 'asset', 'feature', 'decision_time', 'available_time', 'event_time', 'value', 'version')
POLL, EVERY = 5, 30          # seconds between requests, and between stand-in decisions
MINUTE = timedelta(minutes=1)


def fetch(path, **params):
    url = f'{BASE}/{path}?' + urllib.parse.urlencode({'symbols': ','.join(SYMBOLS), **params})
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)


def utc_now():
    return datetime.now(timezone.utc)


def parse(stamp):
    """Alpaca sends nanoseconds; keep microseconds."""
    head, _, fraction = stamp.rstrip('Z').partition('.')
    return datetime.fromisoformat(f'{head}.{(fraction + "000000")[:6]}+00:00')


def collect(seconds, get=fetch, now=utc_now, sleep=time.sleep, say=print):
    """Return (live rows, backtest rows). Failed requests are skipped, never filled in."""
    started = now()
    quotes, bars, decisions, live = {}, {}, [], []
    next_decision = started + timedelta(seconds=POLL)

    def poll():
        try:
            data = get('latest/quotes')['quotes']
            received = now()                       # observed at ingestion
            for symbol, q in data.items():
                quotes[symbol] = (received, q['t'], (q['ap'] + q['bp']) / 2)
            since = (started - MINUTE).isoformat()
            data = get('bars', timeframe='1Min', start=since, limit=1000)['bars']
            received = now()
            for symbol, items in data.items():
                for bar in items:
                    opened = parse(bar['t'])
                    if received >= opened + MINUTE:    # ignore bars that are still forming
                        bars.setdefault((symbol, opened), (received, bar['c']))
        except (OSError, ValueError, KeyError) as exc:
            say(f'request failed, skipped: {type(exc).__name__}')

    while (now() - started).total_seconds() < seconds:
        poll()
        decided = now()
        if decided >= next_decision and quotes:
            ident = f'd{len(decisions) + 1}'
            decisions.append((ident, decided))
            for symbol, (received, stamp, value) in sorted(quotes.items()):
                live.append((ident, symbol, 'quote_mid', decided.isoformat(), received.isoformat(), stamp,
                             value, 'alpaca latest quote'))
            next_decision = decided + timedelta(seconds=EVERY)
            say(f'{ident}: {decided:%H:%M:%S} UTC')
        sleep(POLL)

    if decisions:                                  # wait for the last decision's minute to close
        closes = decisions[-1][1].replace(second=0, microsecond=0) + MINUTE
        while (now() - closes).total_seconds() < 20:
            sleep(POLL)
            poll()

    backtest = []
    for ident, decided in decisions:
        opened = decided.replace(second=0, microsecond=0)
        for symbol in SYMBOLS:
            seen = bars.get((symbol, opened))      # never observed -> unknown, not guessed
            backtest.append((ident, symbol, 'minute_bar_close', decided.isoformat(),
                             seen[0].isoformat() if seen else '', opened.isoformat(),
                             seen[1] if seen else '', 'alpaca 1Min bar'))
    return live, backtest


def write(path, rows):
    with path.open('x', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--minutes', type=float, default=5)
    p.add_argument('--out', type=Path, default=Path('alpaca_run'))
    args = p.parse_args()
    if not 0 < args.minutes <= 60:
        p.error('--minutes must be above 0 and at most 60.')
    live, backtest = collect(args.minutes * 60, say=lambda m: print(m, flush=True))
    if not live:
        p.error('Nothing was recorded. Check the network connection.')
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = f'{utc_now():%Y%m%d-%H%M%S}'
    for name, rows in (('live', live), ('backtest', backtest)):
        path = args.out / f'{stamp}-{name}.csv'
        write(path, rows)
        print(f'wrote {path} ({len(rows)} rows)')


if __name__ == '__main__':
    main()
