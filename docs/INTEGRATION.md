# Connecting a pipeline to quant

quant checks one thing: **had each input your pipeline used actually arrived by the decision's cutoff?** Any instrument, provider, strategy or model type. It needs no broker connection, no trading calendar and no feature store.

## Two calls

Python 3.10+ (the `python3` built into macOS is often 3.9 and is refused at import), standard library only. Put the quant folder on the path (`PYTHONPATH=/path/to/quant`, or `sys.path.append`). There is no pip package yet.

```python
from asof_recorder import Recorder, summarize

rec = Recorder('asof_log', pipeline_id='signal')

price = rec.receive('mid_price', fetch_price(), source='my-feed')  # 1. where the data arrives
x = rec.decide('ANY-ASSET', [price])                               # 2. immediately before predicting
prediction = model.predict(x['mid_price'])                         # use what decide() returns

print(summarize(rec.audit()))
```

`receive()` stamps the arrival time and names the version by a hash of its content. `decide()` stamps the cutoff, writes one row per input and returns `{feature: value}`. `audit()` writes `report.json`, `findings.csv` and `memo.html` beside `selection_log.csv`.

A runnable version: [examples/recorder/minimal.py](../examples/recorder/minimal.py).

### Where exactly to call them

- **`receive()`**: in the function that gets the response, reads the message or takes the item off the queue, before any resampling or feature work. Calling it later records a later arrival than the truth.
- **`decide()`**: the last statement before the model or rule runs. Pass `cutoff=` when the decision is defined at a fixed instant (bar close, auction, gate closure); otherwise it is the moment of the call.
- **Derived features**: record the value you pass to the model. If you compute it after receipt, receive the computed value where you compute it; its inputs are only checked if you record them too.

### Data you did not just receive (training, backtests, caches)

```python
rec = Recorder('asof_log', pipeline_id='signal', stage='backtest')   # or training, validation
x = rec.historical('mid_price', row.price, available_time=row.received_at)   # None if never recorded
rec.decide('ANY-ASSET', [x], cutoff=row.decision_time)
```

`available_time` must come from a record made when the value first arrived. **If nothing was recorded, pass `None`.** The result is then "unknown", and no amount of processing can recover it: start recording now and judge the history from that date. In these stages `receive()` is refused, because the time you load a file is not the time its contents arrived.

### Options

| Need | Use |
|---|---|
| A feed that is normally old (quarterly, weekly) | `max_age_hours=24*100` on that input |
| No freshness rule for an input | `max_age_hours='none'` |
| An object that cannot be hashed by content | `version='your-id'` |
| Sensitive values | `Recorder(..., keep_sources=False)` (by default a compressed copy of each value is kept in `sources/`) |
| Only the log, no Recorder | [integrations/selection_log.py](../integrations/selection_log.py), one file you can copy |

One writer per folder. If a write fails (full disk), `decide()` warns and returns the values so the pipeline continues. Programming errors (naive timestamps, unhashable values) raise.

## Command line

```bash
python3 audit.py asof_log/selection_log.csv --summary
python3 audit.py asof_log/selection_log.csv --max-age-hours 72 --output report.json --memo-output memo.html
```

Exit status: `0` no listed issue, `1` findings (including unknown availability), `2` invalid input or a file error. The command line and Recorder accept up to 1,000,000 rows / 200 MB; the browser upload accepts 100,000 rows / 10 MB.

## The CSV contract (any language)

UTF-8, one row per feature version **actually selected** for one decision. Import it in the browser (`python3 app.py`) or use the command line.

| Column | Required | Meaning |
|---|---|---|
| `decision_id` | yes | One prediction, order decision or training example |
| `asset` | yes | Any identifier |
| `feature` | yes | Feature name |
| `decision_time` | yes | The cutoff |
| `available_time` | yes | When this exact version first became usable by your system; empty if not observed |
| `pipeline_id`, `run_id`, `stage` | no | Rows are only compared within the same three |
| `source`, `version` | no | Where it came from and which revision |
| `event_time` | no | What the value describes. May be after the decision; never used to judge lateness |
| `max_age_hours` | no | Freshness limit for this row, or `none` |

Timestamps are ISO 8601 with `Z` or an offset. Naive times are rejected. Missing means unknown. Other columns are ignored.

**Upgrading older logs.** 0.7.0 and 0.8.0 logs keep working while you use only the fields they have. Otherwise rows go to `selection_log.v2.csv` with a warning; the old file is not rewritten.

## Worked examples (all SYNTHETIC)

[examples/recorder/](../examples/recorder/) runs end to end; each has clean, late and unknown cases:

| Script | Pipeline | Model |
|---|---|---|
| `equity_ml.py` | Equity return, training then inference | Least-squares regression |
| `crypto_signal.py` | One-minute signal | Momentum rule |
| `fx_backtest.py` | Rate-fix backtest | Threshold rule |
| `energy_forecast.py` | Day-ahead forecast with future target times | Linear formula |

They use a simulated clock so results repeat. [examples/pipelines/](../examples/pipelines/) holds the same kind of cases as ready-made CSV files.

## What works generically, what needs an adapter, what is unsupported

**Works for any pipeline:** the arrival-versus-cutoff checks, unknown and unreadable timestamps, per-row freshness, duplicates and conflicting cutoffs, the CSV import, command line, Python function, Recorder, reports and memo.

**Needs a small adapter you write:** anything not in Python (write the CSV); a feature store or database that already holds arrival times (map its columns); frameworks that load a whole dataframe at once, such as Freqtrade strategies (there is no ready-made adapter).

**Unsupported:** train/validation/test separation, label availability, preprocessing fit, survivorship bias and other leakage; look-ahead inside feature code (for example `shift(-1)`); inputs the model reads without going through the log; whether timestamps are true or a clock is right; recovering times that were never recorded; streaming alerts; several writers to one log.

## Existing tools

Checked against their documentation on 28 December 2026. If one already covers your need, use it.

- **[Freqtrade lookahead analysis](https://www.freqtrade.io/en/stable/lookahead-analysis/)** reruns backtests and compares indicators and signals to find strategies that use future candles. It finds bugs in strategy code, which quant cannot. It works on Freqtrade strategies, and its page does not address when data would have arrived.
- **[Feast point-in-time joins](https://docs.feast.dev/getting-started/concepts/point-in-time-joins)** build historical feature values as of each row's timestamp, and with `filter_by_created_timestamp=True` exclude rows created later (in supporting stores). If your features already live in Feast, that is the better tool for preventing late joins.
- **quant** adds convenience for pipelines that use neither: two calls record what was actually selected with the arrival time observed, and the audit reports unknown provenance explicitly instead of dropping or passing it. It only checks and reports; it does not build datasets or test strategy code.

No claim of novelty, and no evidence yet that teams want it.

## The one real integration

A separate project, gold-prediction, forecasts COMEX gold futures. Its own adapter (not the Recorder) writes the CSV contract when each scheduled hourly forecast is issued. Audit it with `python3 audit.py <that project>/backend/data/provenance/selection_log.csv --summary`. Only that hourly path is instrumented.
