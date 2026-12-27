# AsOf
### Could your model actually know that?

A local research tool that checks whether the selected version of a feature was available when a model made its decision. Python 3.10+ standard library and plain HTML/CSS/JavaScript. No packages to install, accounts, external services or model calls.

![Audit of the synthetic sample](screenshots/desktop-demo.png)

## Start

From this folder:

```bash
python3 app.py
```

Open http://127.0.0.1:8765. Stop with Ctrl+C. Use `--port` if 8765 is taken. The server listens on loopback only and is not meant to be deployed.

## 60-second demo

1. Click **Load sample**. It is tagged *Synthetic*.
2. Click **Run audit**. Four of 8 rows are flagged.
3. Read the selected finding: a generation figure arrived 2 hours after the decision (CSV row 3).
4. Select the other findings: unknown availability, a 74-hour-old forecast, a feature selected twice.
5. Set the buffer to `5` and run again. The price that arrived 2 seconds before the decision is now flagged too.
6. Download the JSON report or the findings CSV.

**Load clean sample** shows a run with no listed issue. **Download template** gives an empty CSV with the required header.

## CSV contract

UTF-8, comma-separated, one row per **selected** `decision_id` + `asset` + `feature`. It is a selected-feature log, not a raw revision archive.

| Column | Definition |
|---|---|
| `decision_id` | Stable identifier of the prediction or order decision |
| `asset` | Instrument, zone or other entity |
| `feature` | Feature name |
| `decision_time` | Actual decision cutoff |
| `available_time` | Earliest instant **this exact version** was accessible to your system, including publication and ingestion latency |

Extra columns are ignored.

**Timestamps:** ISO 8601 date and time with `Z` or an offset, for example `2026-01-02T10:00:00Z` or `2026-10-25T02:30:00+02:00`. Up to microsecond precision. Timestamps without a timezone are rejected. Explicit offsets keep repeated daylight-saving hours distinct.

**Never derive `available_time`** from event time, forecast target time, download time, file modification time or an assumed delay. If you do not know it, leave it empty. Future event or target times are normal for forecasts: a 16:00 forecast published at 09:00 can inform a 10:00 decision.

**Limits:** 10 MB and 100,000 rows. One field may hold at most 131,072 characters.

## Command line

```bash
python3 audit.py examples/clean_features.csv                 # exit 0
python3 audit.py examples/energy_features.csv                # exit 1
python3 audit.py examples/energy_features.csv \
    --max-age-hours 24 --safety-seconds 5 \
    --output report.json --csv-output findings.csv
```

| Exit | Meaning |
|---|---|
| 0 | No listed issue detected |
| 1 | At least one finding, including unknown availability |
| 2 | Invalid input or settings, or a file could not be read or written |

## Findings

| Code | Group | Meaning |
|---|---|---|
| `FUTURE_DATA` | Timing violation | `available_time` is after `decision_time` |
| `SAFETY_MARGIN` | Timing violation | Available in time, but with less lead than the buffer. At buffer 0, equal times are accepted |
| `UNKNOWN_AVAILABILITY` | Cannot assess | `available_time` is empty |
| `INVALID_AVAILABLE_TIME` | Cannot assess | Availability timestamp is unreadable or has no timezone |
| `INVALID_DECISION_TIME` | Cannot assess | Decision timestamp is missing, unreadable or has no timezone |
| `STALE_DATA` | Review | Available longer before the decision than the freshness threshold (default 24 h) |
| `DUPLICATE_SELECTION` | Review | Same decision/asset/feature selected again; later rows are flagged, check the first too |
| `INCONSISTENT_DECISION_TIME` | Review | A decision/asset has another cutoff than on its first row |
| `MISSING_IDENTITY` | Review | Empty `decision_id`, `asset` or `feature` |
| `INVALID_ROW` | Review | Wrong number of fields |

**Freshness measures age since availability**, not the age of the observation. A newly published revision of old data counts as fresh.

**Outcomes:** *Issues detected* (any timing violation or review finding), *Insufficient metadata to assess* (only cannot-assess findings), or *No listed issue detected*. A row can have several findings, so group counts overlap. The table and CSV list one line per finding; the JSON lists one entry per flagged row.

Broken quoting, ambiguous headers and missing columns stop the audit with an error. Nothing is repaired or deleted.

## Exports

- **JSON:** dataset name, settings used, counts and every flagged row. It can be large (about 70 MB with 100,000 flagged rows).
- **CSV:** every finding, whatever the on-screen filters or 500-line display limit. Uploaded text that a spreadsheet could read as a formula is prefixed with `'`. `difference_seconds` is computed by AsOf and stays numeric, including negative values.

`difference_seconds` is availability minus decision: positive means after the decision.

## What it cannot establish

It checks the metadata you supply. It does not verify that timestamps are true, see rows missing from your export, detect training leakage, survivorship bias or other forms of look-ahead, build point-in-time joins, estimate profit or certify a backtest.

## Synthetic and real data

Everything in `examples/` is synthetic. **The tool has not been validated on real trading data.** To do so, a future run needs to log, at the moment of each decision:

1. `decision_id`, `asset` and the real decision cutoff.
2. For each feature actually used: its name and the version selected.
3. When that version was first accessible in your system, taken from an ingestion record written at the time.

Item 3 cannot be reconstructed afterwards from event times or a fresh download. Export one row per selected feature with the five columns above.

## Why

Temporal correctness is a known problem, and feature stores address it (see [Feast point-in-time joins](https://docs.feast.dev/getting-started/concepts/point-in-time-joins)). The hypothesis here is only that a lightweight CSV audit is convenient where no such infrastructure exists. Demand from quant firms has not been validated.

## Tests

```bash
python3 -m unittest discover -s tests
```

See [VALIDATION.md](VALIDATION.md) for what was actually run.
