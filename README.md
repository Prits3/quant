![quant — Research without hindsight. Check inputs, compare models, inspect evidence.](docs/assets/quant-cover.png)

Check Python trading pipelines for future-data dependencies, compare models with chronological validation, and inspect evidence-backed AI reviews.

**[Demo](https://prits3.github.io/quant/)** · **[Quick Start](#quick-start)** · **[Integration guide](docs/INTEGRATION.md)**

![The app: a flawed pipeline flagged, then a clean one taken through a chronological experiment, AI review and holdout](docs/walkthrough.gif)

*A real session in the local app on synthetic data. The demo link shows recorded samples and runs nothing.*

## Does your feature code use future rows?

**Catch lookahead bias in your own Python feature or signal function, then compare models with walk-forward (time-series) validation.** A local research tool for trading ML: point-in-time data checks, future-data dependency tests and a reproducible report. Any instrument, any market. Formerly named AsOf; file and command names keep the `asof_` prefix.

![The Research view: a flawed synthetic pipeline with the changed columns, timestamps, full-data and truncated-data values](docs/research.png)

## Quick start

```bash
python3 research.py demo
```

Python 3.10+, nothing to install, no model calls. It runs a clean and a deliberately flawed pipeline on **synthetic** stock, crypto and FX data, catches a negative shift, a centred rolling window and full-dataset normalisation, leaves the trailing window alone, and writes a report with a command that reproduces each finding.

Or do it in the app: `python3 app.py`, open http://127.0.0.1:8765, choose **Research**, pick an example and press **Run check**.

## Check your own function

```python
# my_adapter.py
import pandas as pd
from my_project.features import make_features      # your existing function

ATOL, RTOL = 1e-9, 1e-9
TARGET_COLUMNS = ['target']
ROW_STAMP = 'close'   # or 'open' if rows are stamped when the bar starts. Check your data vendor.

def load_data(path):
    return pd.read_csv(path, parse_dates=['timestamp'], index_col='timestamp')

def compute_features(data):
    return make_features(data)
```

```bash
python3 research.py check --adapter my_adapter.py --data prices.csv
# or make it selectable in the app
python3 research.py register --adapter my_adapter.py --data prices.csv
```

The function runs on the full dataset, then again on the data cut off at several past points. A value up to a cutoff that changes when later rows are removed is reported as a **potential future-data dependency**. The [research guide](docs/RESEARCH.md) covers the adapter, experiments, the holdout, agents and the limits. [adapter_template.py](examples/research/adapter_template.py) is the file to copy.

**Know what a clean result means.** It means no change was seen at the tested cutoffs. It does not show the code is free of look-ahead: revised data and survivorship are invisible to it. Bars stamped at their open time are tested only if your adapter says so (`ROW_STAMP = 'open'`), and columns precomputed from future data only raise heuristic warnings, which can miss them.

The idea is not new: [Freqtrade's lookahead-analysis](https://www.freqtrade.io/en/stable/lookahead-analysis/) compares backtests on sliced data for Freqtrade strategies. What this adds is running it on a plain function, without moving your code into a framework.

### Two leaks that cutting off later rows cannot see

| Leak | What quant does | What it still misses |
|---|---|---|
| Bars stamped at their **open** time but used as if complete | With `ROW_STAMP = 'open'`, alters the values not yet known in that row. A feature that moves is reported and blocks experiments | It cannot tell from the data: an undeclared or wrong `ROW_STAMP` is not detected |
| A dataset column **already computed** from later rows | Warns about columns that copy or track later rows, or correlate unusually strongly with your target | Weak or transformed leaks; honest columns can be flagged |

With `'open'`, a decision for a row is taken to happen at its timestamp, and only `open` is known then unless you list more in `KNOWN_AT_STAMP`.

### If an agent review fails

The failed step is shown with its reason, the check and experiment results are kept, and you can request the review again. A rejected key, unknown model, cut-off reply and timeout were [tried against the live API](VALIDATION.md). Rate limits and server errors are tested only with scripted agents.

## The second check: did the data arrive in time?

A separate audit answers a different question: was each feature version your model used **available** when it decided? It needs genuine arrival times, from a CSV or the two-call [Recorder](docs/INTEGRATION.md). The rest of this page is about that audit.

![The sample demo: the findings table with the evidence for row 3 open](docs/desktop.png)

For quant researchers and data engineers. You give it a CSV of the feature versions a model used; it flags versions that arrived after the decision, unknown or ambiguous timestamps and other points to review, row by row. It uses the Python standard library and plain HTML/CSS/JavaScript: no external services, no AI. An **optional** agent review adds Claude agents that examine the findings.

## Run the availability audit

```bash
python3 app.py
```

Open http://127.0.0.1:8765 (`--port` changes it). Your data stays on your computer.

To keep it running after the terminal closes (macOS and Linux): `python3 launch.py start`, `python3 launch.py status`, `python3 launch.py stop`. Starting twice does not create a second copy. It does not restart after a reboot.

To look without installing anything, open [`site/index.html`](site/index.html) from a download of this repository. It is an **interactive sample demo** with precomputed results; it does not audit uploads.

## Agent review (optional)

![The agent view with scripted stand-in agents (no AI), one agent's cited findings open](docs/agents.png)

One-time setup, then start the app from the virtual environment:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-agents.txt
ant auth login     # or set ANTHROPIC_API_KEY
.venv/bin/python app.py
```

`ant` is the [Anthropic CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart). The startup line says whether agent review is on, and why if not. Run an audit, open **Agents**, tick the consent box, then **Start agent review**.

| Agent | Role |
|---|---|
| Coordinator | **Code, no model.** Assigns work, verifies citations, assembles the report |
| Data inspector | Schema, missing fields, timestamp quality |
| Availability investigator | Was each version available at the decision |
| Leakage reviewer | Future information, revised data, suspicious joins |
| Independent reviewer | Runs after the three; challenges each claim |

**What keeps it honest**

- Finding results come from the engine. An agent claim is *confirmed* only where the engine found a timing violation; otherwise it is lowered to *possible* or *unknown*.
- Every cited cell is compared with the file by code. A mismatch marks the claim *unsupported*, whatever the reviewer says.
- Agents have two read-only tools, can read at most 60 rows of seven allowed columns, and are told to treat cell text as data. On large files they see only part; the report states how much.

Research runs have their own two agents; see the [research guide](docs/RESEARCH.md#agents).

**Cost and data.** Model `claude-opus-5-6`, billed to your account, capped at $1.00 per run (`--agent-budget`). The cap reserves the worst case before each request. A cancelled request is charged at its worst case. Excerpts go to Anthropic (this model requires 30-day data retention); do not use it on data you may not share. Calls opt into the provider's server-side model fallback for refusals.

`--fixture-agents` runs **scripted stand-ins with no AI**, clearly labelled, for demonstrations without a credential. Runs are kept in memory and lost on restart. The static sample demo has no agents.

## Evidence memo

**Memo** in the header downloads one self-contained page to share: which inputs arrived too late, which could not be verified, what to check before relying on the result, what would change that conclusion, the assumptions and the missing information. Statements about the data link to the rows, which are reproduced after the first page. It is written by fixed rules from the audit, not by AI. See [the sample memo](examples/evidence-memo.html) (download it, then open in a browser).

The memo can only speak for the timestamps you supply. It does not know what was decided or why. It contains rows from your file, so share it only with people who may see them.

```bash
python3 audit.py examples/energy_features.csv --memo-output memo.html --output report.json
```

## The screen

A dense, single-screen layout: one header line (**Findings · Agents · Reports**, the file, **Open**, **Settings**, **Run**, **Memo**, **Export**), a one-line row count and the findings table. **lag** is available minus decision, so a positive number arrived too late. Select a row for its timestamps and explanation.

![The findings table for the sample file](docs/workflow.png)

## 60-second walkthrough

1. Click **Load sample**. It loads the synthetic file and audits it; no model is called.
2. Select the first finding: CSV row 3, both timestamps, and *Available 2 hours after decision*.
3. Read why it matters, what record to check and what is still unknown.
4. Select the others: unknown availability, a 74-hour-old forecast, a feature selected twice.
5. In **Settings** set the buffer to `5`, then **Run**: a price that arrived 2 seconds before the decision is flagged too.
6. Download the **Memo** to share, or **Export** the findings CSV and JSON report.

## Samples and reports (synthetic)

| File | Contents |
|---|---|
| [energy_features.csv](examples/energy_features.csv) | Deliberately flawed: [report](examples/expected-report.json), [findings](examples/expected-findings.csv) |
| [clean_features.csv](examples/clean_features.csv) | No listed issue: [report](examples/clean-report.json), [findings](examples/clean-findings.csv) |
| [template.csv](examples/template.csv) | Required header only |

## Architecture

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0B1424','primaryTextColor':'#F8F3E7','primaryBorderColor':'#7FB39A','lineColor':'#7FB39A','secondaryColor':'#3E5351','tertiaryColor':'#070E1B','edgeLabelBackground':'#3E5351'}}}%%
flowchart LR
  CSV[Your CSV] --> Engine[audit.py<br>all checks]
  Engine --> CLI[Command line<br>JSON / CSV]
  Engine --> Server[app.py<br>127.0.0.1 only] --> UI[index.html]
  Engine -->|tools/build_demo.py| Site[site/<br>precomputed sample demo]
  Server -.optional.-> Swarm[swarm.py<br>coordinator + verifier]
  Swarm --> Agents[3 specialists in parallel] --> Reviewer[independent reviewer]
```

There is one implementation of the checks. The browser only displays results; model credentials stay in the Python process.

## Data contract

UTF-8, comma-separated, one row per **selected** `decision_id` + `asset` + `feature` (not a raw revision archive). Extra columns are ignored.

| Column | Definition |
|---|---|
| `decision_id` | Stable identifier of the prediction or order decision |
| `asset` | Instrument, zone or other entity |
| `feature` | Feature name |
| `decision_time` | Actual decision cutoff |
| `available_time` | Earliest instant **this exact version** was accessible to your system, including publication and ingestion latency |

Timestamps are ISO 8601 with `Z` or an offset (`2026-10-25T02:30:00+02:00`), up to microseconds. Naive times are rejected.

**Never derive `available_time`** from event or forecast target time, quote time, a later download, file modification time or an assumed delay. Leave it empty if unknown.

Optional columns `pipeline_id`, `run_id`, `stage` (training, validation, inference, backtest), `source`, `version` and `event_time` are defined in the [integration guide](docs/INTEGRATION.md). Missing ones stay unknown. For training rows, `decision_time` is the historical cutoff being simulated. A clean result does **not** verify train/test separation, label availability, preprocessing fit, survivorship bias or other leakage; each report lists these under `not_assessed`.

Limits: 10 MB and 100,000 rows in the browser; 1,000,000 rows and 200 MB on the command line and in Python; 131,072 characters per field. An optional `max_age_hours` column sets freshness per row.

## Findings

| Code | Group | Meaning |
|---|---|---|
| `FUTURE_DATA` | Timing violation | Available after the decision |
| `SAFETY_MARGIN` | Timing violation | Less lead than the buffer (at 0, equal times are accepted) |
| `UNKNOWN_AVAILABILITY` | Cannot assess | `available_time` is empty |
| `INVALID_AVAILABLE_TIME` / `INVALID_DECISION_TIME` | Cannot assess | Unreadable or no timezone |
| `STALE_DATA` | Review | Available longer before the decision than the threshold (default 24 h). This is age since availability, not age of the observation |
| `DUPLICATE_SELECTION` | Review | Selected again; later rows are flagged |
| `INCONSISTENT_DECISION_TIME` | Review | Cutoff differs from the first row for that decision and asset |
| `MISSING_IDENTITY` | Review | Empty identifier |
| `INVALID_ROW` | Review | Wrong number of fields |

A row can have several findings, so group counts overlap. Broken quoting, ambiguous headers and missing columns stop the audit. Nothing is repaired or deleted.

## Command line

```bash
python3 audit.py examples/energy_features.csv --safety-seconds 5 --output report.json --csv-output findings.csv
```

Exit status: `0` no listed issue, `1` findings (including unknown availability), `2` invalid input or a file error.

## Exports and large files

The CSV lists every finding, regardless of screen filters; uploaded text that a spreadsheet could read as a formula is prefixed with `'`. The JSON holds the settings used, one `reference` entry per finding type with its explanation, and every flagged row. `difference_seconds` is availability minus decision.

The table shows the first 500 findings. The worst case, 100,000 flagged rows, produces a JSON report of about 53 MB and needs several hundred MB of memory. This is a research-desk tool, not a pipeline for very large datasets; audit large histories in parts, noting that duplicate and cutoff checks only compare rows within one file.

## Connect your pipeline

```python
from asof_recorder import Recorder, summarize

rec = Recorder('asof_log', pipeline_id='signal')
price = rec.receive('mid_price', fetch_price())   # where the data arrives
x = rec.decide('ANY-ASSET', [price])              # immediately before predicting
print(summarize(rec.audit()))
```

No CSV to assemble, standard library only. The [integration guide](docs/INTEGRATION.md) covers training and backtests, what needs an adapter and what is unsupported. Runnable [synthetic examples](examples/recorder/): equity (training and inference), crypto, FX backtest, energy forecast.

## Try it on live data

```bash
python3 integrations/alpaca_live.py --minutes 5
```

Records Alpaca's public crypto prices as they arrive (no API key, no orders) and writes two CSV files to `alpaca_run/`: the quotes actually in hand at each decision, and a backtest-style join on one-minute bar stamps, which uses bars before they are complete. Open each in quant. The arrival times are observed; the decisions are stand-ins made by the script, so a clean live file is expected and says nothing about a real pipeline.

## What the availability audit cannot establish

It checks the metadata you supply. It cannot show the timestamps are true, see rows missing from your export, detect training leakage, survivorship bias or other look-ahead, estimate profit or certify a backtest.

The example files are synthetic. Both checks have been run on one real project, a separate gold-futures forecaster; no other market or pipeline has been validated with real records. No outside user has tried it.

## Related work

[Freqtrade's lookahead analysis](https://www.freqtrade.io/en/stable/lookahead-analysis/) finds future-candle use in strategy code; [Feast](https://docs.feast.dev/getting-started/concepts/point-in-time-joins) builds point-in-time datasets and can filter on creation time. Both do things quant does not. quant records what a pipeline actually used and reports whether it had arrived. See the [comparison](docs/INTEGRATION.md#existing-tools).

## Verify it yourself

```bash
python3 -m unittest discover -s tests
cd tests/browser && npm ci && npx playwright install chromium && npm test
```

Tests use scripted agents and never call a model. Node and Playwright are needed only for browser tests; `BROWSER_CHANNEL=chrome` uses an installed Chrome. Results of the last run are in [VALIDATION.md](VALIDATION.md). After changing `index.html`, the engine or samples, run `python3 tools/build_demo.py`.

## Publishing the sample demo

Publish **only** `site/`. Never expose `app.py` as a public service.

- **GitHub Pages:** push the repository, set Settings → Pages → Source to *GitHub Actions*, then run the *Publish sample demo* workflow by hand.
- **Any static host:** upload the two files in `site/`.

MIT licensed. No third-party code is included.
