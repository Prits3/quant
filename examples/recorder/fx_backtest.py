"""SYNTHETIC. FX rate-fix rule replayed over stored records."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from asof_recorder import Recorder, summarize  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix='asof-'))

UTC = timezone.utc
rec = Recorder(OUT, pipeline_id='synthetic-fx', stage='backtest', run_id='bt-1')
for day, arrived_minute, rate in [(5, 0, 1.0812), (6, 1, 1.0820), (7, 9, 1.0805), (8, None, 1.0831)]:
    cutoff = datetime(2026, 1, day, 16, 5, tzinfo=UTC)
    arrived = None if arrived_minute is None else datetime(2026, 1, day, 16, arrived_minute, tzinfo=UTC)  # day 7 LATE, day 8 UNKNOWN
    fix = rec.historical('rate_fix', rate, available_time=arrived, source='synthetic-rates',
                         event_time=datetime(2026, 1, day, 16, tzinfo=UTC))
    x = rec.decide('EURUSD', [fix], cutoff=cutoff)
    position = 1 if x['rate_fix'] > 1.081 else -1
print(summarize(rec.audit()))
