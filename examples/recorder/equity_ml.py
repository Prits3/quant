"""SYNTHETIC. Equity return model: least-squares training on point-in-time rows, then one live prediction."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from asof_recorder import Recorder, summarize  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix='asof-'))

UTC = timezone.utc
rec = Recorder(OUT, pipeline_id='synthetic-equity', stage='training', run_id='fit-1')

# (quarter close, earnings surprise, when it was recorded as arriving, next-day return)
HISTORY = [
    (datetime(2024, 2, 1, 21, tzinfo=UTC), 0.8, datetime(2024, 2, 1, 12, tzinfo=UTC), 0.012),
    (datetime(2024, 5, 2, 20, tzinfo=UTC), -0.4, datetime(2024, 5, 2, 11, tzinfo=UTC), -0.006),
    (datetime(2024, 8, 1, 20, tzinfo=UTC), 1.5, datetime(2024, 8, 9, 11, tzinfo=UTC), 0.019),   # a restatement: LATE
    (datetime(2024, 11, 1, 20, tzinfo=UTC), 0.2, None, 0.001),                                  # vendor backfill: UNKNOWN
]
x_train, y_train = [], []
for cutoff, surprise, arrived, label in HISTORY:
    feature = rec.historical('eps_surprise', surprise, available_time=arrived, source='synthetic-filings',
                             max_age_hours=24 * 7)
    x_train.append(rec.decide('ACME', [feature], cutoff=cutoff)['eps_surprise'])
    y_train.append(label)

mean_x, mean_y = sum(x_train) / len(x_train), sum(y_train) / len(y_train)
slope = sum((a - mean_x) * (b - mean_y) for a, b in zip(x_train, y_train)) / sum((a - mean_x) ** 2 for a in x_train)

now = datetime(2025, 2, 3, 20, tzinfo=UTC)  # simulated clock
live = Recorder(OUT, pipeline_id='synthetic-equity', stage='inference', run_id='predict-1', clock=lambda: now)
surprise = live.receive('eps_surprise', 0.6, source='synthetic-filings', max_age_hours=24 * 7)
x = live.decide('ACME', [surprise])
prediction = mean_y + slope * (x['eps_surprise'] - mean_x)
print(f'prediction {prediction:+.4f}')
print(summarize(live.audit()))
