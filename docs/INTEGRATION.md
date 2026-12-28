# Connecting a pipeline to AsOf

AsOf checks one thing: **were the inputs your pipeline used available at the relevant decision time?** It works on any market or asset, because it only reads a table of records. It does not connect to a broker, load a model or know any trading calendar.

## The contract

UTF-8 CSV, one row per feature version **actually selected** for one decision.

| Column | Required | Meaning |
|---|---|---|
| `decision_id` | yes | Stable identifier of one prediction, order decision or training example |
| `asset` | yes | Any identifier: symbol, pair, contract, bidding zone |
| `feature` | yes | Feature name |
| `decision_time` | yes | The cutoff: after this instant the decision could not use new information |
| `available_time` | yes | When **this exact version** first became usable by your system. Empty if you did not observe it |
| `pipeline_id` | no | Which pipeline produced the row |
| `run_id` | no | Which execution of it |
| `stage` | no | `training`, `validation`, `inference` or `backtest` |
| `source` | no | Where the value came from |
| `version` | no | Which revision or content hash was used |
| `event_time` | no | What the value describes (bar time, quote time, forecast target). May be later than the decision |

Rules:

- Timestamps are ISO 8601 with `Z` or an offset. Naive times are rejected.
- A missing column or empty cell means **unknown**. Nothing is inferred or filled in.
- `event_time` is never used to judge lateness. A forecast for tomorrow that arrived yesterday is fine.
- When `pipeline_id`, `run_id` or `stage` are present, duplicate and cutoff checks only compare rows that share them.
- Other columns are ignored.

### Training examples

`decision_time` is the **historical prediction cutoff being simulated**, not when the training job ran. `available_time` is when the selected version genuinely became available back then. A value downloaded today for a 2022 row has no known historical availability unless a record from 2022 says so: leave it empty.

A clean result does **not** verify train/validation/test separation, that labels existed before fitting, that preprocessing was fitted only on training data, survivorship bias, or other leakage. Every report lists these under `not_assessed`.

## Where to record

1. **At ingestion**, right after the response or file arrives, take `datetime.now(timezone.utc)` and keep it with the value. Keep the raw record too, so it can be checked later.
2. **At feature selection**, immediately before the model predicts, write one row for each version actually passed to it, with the decision cutoff. A row written from what "should" have been used proves nothing.

[integrations/selection_log.py](../integrations/selection_log.py) is a single standard-library file you can copy into a project:

```python
from datetime import datetime, timezone
from selection_log import SelectionLog

price = fetch_price()                          # your code
received = datetime.now(timezone.utc)          # observed, not estimated

SelectionLog('selection_log.csv').record(
    decision_id='2026-01-02T10:00:00Z|BTC-USD', asset='BTC-USD',
    decision_time=datetime.now(timezone.utc),
    pipeline_id='signal', run_id='2026-01-02', stage='inference',
    features=[{'feature': 'mid_price', 'available_time': received,
               'source': 'my-exchange', 'version': 'tick-1', 'event_time': price.exchange_time}])
```

**Upgrading from 0.7.0.** A log with the old six columns keeps working while you pass only the old fields. The first time you pass `pipeline_id`, `run_id`, `stage`, `source` or `event_time`, rows go to `selection_log.v2.csv` instead, with a warning; the old file is not rewritten. `record()` returns the path it wrote, so point your audit at that.

It is single-writer. Add a lock if several processes append to one file.

## Running the audit

Browser: `python3 app.py`, open the CSV, set the freshness threshold to suit the feed (there is no market calendar; a weekly series needs more than the 24 h default), **Run**.

Command line, for CI or a scheduled job:

```bash
python3 audit.py selection_log.csv --max-age-hours 72 --output report.json --csv-output findings.csv --memo-output memo.html
```

Exit status: `0` no listed issue, `1` findings (including unknown availability), `2` invalid input or a file error.

Python:

```python
from audit import audit

report = audit(open('selection_log.csv', encoding='utf-8').read(), max_age_hours=72, safety_seconds=0)
report['outcome']       # 'no_listed_issue' | 'insufficient_metadata' | 'issues_detected'
report['findings']      # one entry per flagged row
report['provenance']    # which optional fields were supplied, and on how many rows
report['not_assessed']  # what this audit could not check
```

## Examples

[examples/pipelines/](../examples/pipelines/) holds four **synthetic** files (crypto inference, equity training, FX backtest, energy forecast). Each has a clean row, a late row and a row of unknown availability. They show the common format; they are not integrations with any market. The energy file has forecast target times after the decision, which is legitimate.

## The one real integration: gold-prediction

A separate project that forecasts COMEX gold futures (GC=F). Its adapter (`backend/app/provenance.py` there) writes `decision_id, asset, feature, decision_time, available_time, version, event_time, model` when a scheduled hourly forecast is issued, and keeps a compressed copy of each source record named by its hash. It supplies no `pipeline_id`, `run_id` or `stage`, so those show as unknown. Audit it with:

```bash
python3 audit.py ~/gold-prediction/backend/data/provenance/selection_log.csv
```

Only that hourly path is instrumented. No other market or pipeline has been validated with real records.
