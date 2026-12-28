"""SYNTHETIC. Momentum signal on a fixed one-minute cutoff; one tick arrives after it and is still used."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from asof_recorder import Recorder, summarize  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix='asof-'))

clock = [datetime(2026, 3, 7, 12, 0, tzinfo=timezone.utc)]  # simulated clock
rec = Recorder(OUT, pipeline_id='synthetic-crypto', run_id='live-1', clock=lambda: clock[0])
last = None
# (minute, seconds from the minute mark at which the price arrived)
for minute, offset in [(1, -0.4), (2, -0.2), (3, +0.25), (4, -0.3)]:   # minute 3 is LATE
    mark = datetime(2026, 3, 7, 12, minute, tzinfo=timezone.utc)
    clock[0] = mark + timedelta(seconds=offset)
    price = rec.receive('mid_price', 100.0 + minute, source='synthetic-exchange', max_age_hours=0.1)
    # funding is read from a cache that never recorded when it was filled: UNKNOWN
    inputs = [price]
    if minute == 4:
        inputs.append(rec.historical('funding_rate', 0.0001, available_time=None, source='cache'))
    x = rec.decide('BTC-USD', inputs, cutoff=mark)
    signal = 'long' if last is not None and x['mid_price'] > last else 'flat'
    last = x['mid_price']
print(summarize(rec.audit()))
