"""The two calls, with the real clock. Replace fetch_price() and the model with yours."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from asof_recorder import Recorder, summarize  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix='asof-'))


def fetch_price():
    return 101.25  # stands in for your feed


rec = Recorder(OUT, pipeline_id='minimal')
price = rec.receive('mid_price', fetch_price(), source='my-feed')  # 1. when the data arrives
x = rec.decide('ANY-ASSET', [price])                               # 2. immediately before predicting
prediction = x['mid_price'] * 1.001                                # your model
print(summarize(rec.audit()))
