"""SYNTHETIC. Day-ahead power forecast: inputs describe tomorrow, which is fine; arrival is what counts."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from asof_recorder import Recorder, summarize  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix='asof-'))

CET = timezone(timedelta(hours=2))
clock = [datetime(2026, 4, 12, 8, 30, tzinfo=CET)]  # simulated clock
rec = Recorder(OUT, pipeline_id='synthetic-power', run_id='day-ahead', clock=lambda: clock[0])
tomorrow = datetime(2026, 4, 13, 12, tzinfo=CET)
wind = rec.receive('wind_forecast', [31.0, 29.5], source='synthetic-weather', event_time=tomorrow)
clock[0] = datetime(2026, 4, 12, 11, 40, tzinfo=CET)
load = rec.receive('load_forecast', [55.2, 56.1], source='synthetic-grid', event_time=tomorrow)  # LATE for 11:00
outage = rec.historical('outage_notice', 'none', available_time=None, source='emailed-spreadsheet')  # UNKNOWN
x = rec.decide('DE_POWER', [wind, load, outage], cutoff=datetime(2026, 4, 12, 11, tzinfo=CET))
price_forecast = 40 + sum(x['load_forecast']) / 2 - sum(x['wind_forecast']) / 2
print(summarize(rec.audit()))
