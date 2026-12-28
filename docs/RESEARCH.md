# Research guide: future-data checks and chronological experiments

Workflow: **Connect → Check → Experiment → Review → Export**. Everything runs on your computer, from the app's **Research** view or from `research.py`.

> Your adapter is ordinary Python run with your permissions. Run only code you trust.

## Connect

Copy [adapter_template.py](../examples/research/adapter_template.py).

| Name | Needed | Meaning |
|---|---|---|
| `compute_features(data)` | always | Returns a timestamp-indexed DataFrame or Series, a list of dicts with `timestamp`, or `{timestamp: {column: value}}` |
| `ATOL`, `RTOL` | always (or `--atol`, `--rtol`) | Numeric tolerances |
| `load_data(path)` | for pandas | Returns a DataFrame indexed by timestamp. Without it the CSV is read as a list of dicts |
| `TIME_COLUMN` | if not `timestamp` | Name of the timestamp column (list-of-dicts data) |
| `TARGET_COLUMNS` | if your file has labels | Removed from the data before your function sees it, and never compared |
| `target(data)`, `HORIZON`, `TASK` | experiments | Label per timestamp, rows it looks ahead, `regression` or `classification` |
| `fit(X, y, config)`, `predict(model, X)` | optional | Your model. Otherwise a small ridge regression written in this repository |
| `availability(data)` | optional | Rows in the [audit contract](INTEGRATION.md), only with genuine arrival times |
| `ROW_STAMP` | recommended | `'close'` if a row's timestamp is when it was complete, `'open'` if it is when the bar started |
| `KNOWN_AT_STAMP` | with `'open'` | Columns already known at the stamp (default `['open']`) |
| `CONFIG` | optional | Fixed settings, recorded in the report |

Set `TARGET_COLUMNS`, `ATOL`, `RTOL` once in the file so every run is the same. Install pandas with `pip install -r requirements-research.txt` only if your adapter uses it, and run `research.py` with the Python that has your own packages.

## In the app

![Recording: a flawed example flagged, then a clean one taken through experiment, agent review and holdout](walkthrough.gif)

```bash
python3 research.py register --adapter my_adapter.py --data prices.csv --name "my signal"
python3 app.py            # open http://127.0.0.1:8765 and choose Research
```

The six bundled examples are already listed. Select a project, then **Run check**, **Run experiment**, **Agent review** (optional) and **Score holdout once**. Download the report and run file under **Export**. Request a review before scoring the holdout: scoring freezes the configuration until you run the check again.

- Registering is the only way to add a project, and only the command line can do it. The browser sends a project id, an action and your consent; never a path, a command or code.
- A project runs in the folder you registered it from, with that Python. Register from your project's virtual environment to get its packages. Results go to `asof_runs/app-<id>/` there.
- One job runs at a time; others wait as *queued*. A project cannot be started twice. A job is stopped after 10 minutes.
- Jobs are forgotten when the app restarts; results on disk are not.
- `python3 research.py unregister <id>` removes a project. The list is `asof_projects.json` beside the app.
- Anyone who can use your computer's local ports can start a registered project. Do not expose the app to a network.

The static demo shows recorded samples only.

## Check

```bash
python3 research.py check --adapter my_adapter.py --data prices.csv
python3 research.py check ... --cutoff 2025-03-31T16:00:00+00:00 --column my_feature
```

1. Run on the full data twice. If the two differ, the result is **inconclusive**.
2. Run on the data up to each cutoff (8 by default, spread from 30% to 97% of the period).
3. Compare every value at or before the cutoff, including values or rows that appear in one run only.
4. Run the full data once more, to catch state kept between calls.

Exit status: `0` no change detected, `1` potential dependency, `2` could not be assessed.

**Boundary effects.** Rows are only removed from the end, so warm-up periods are unaffected. A resampled or calendar value labelled at the *start* of its period (a daily figure stamped 00:00 on hourly data) is incomplete when a cutoff falls inside the period, so it is reported. That is real look-ahead if you use it before the period ends. Labelled at the period end, the unfinished bar falls after the cutoff and is not compared, so a leak inside it would not show. A leak that only matters when later data contains a new extreme may need more cutoffs (`--cutoffs 30`).

**Open-time bars.** With `ROW_STAMP = 'open'`, a decision for row *t* is taken to happen at *t*. At each cutoff the values not yet known in that row are altered, and any output for the row that moves is reported as a potential dependency, which blocks experiments. If you actually decide after the bar closes, stamp your rows at the close instead.

**Column warnings.** quant also looks for dataset columns that equal or track later rows, and for columns or features correlated with your target at 0.5 or more. These are warnings only.

**What it cannot see.** Open-time bars you did not declare; precomputed future data that is weak or transformed enough to pass the warnings; revised values; survivorship and universe selection; data your function reads from somewhere other than its argument (detected only when obvious); look-ahead that happens not to change any value at the tested cutoffs.

## Experiment

```bash
python3 research.py experiment --run asof_runs/my_adapter
python3 research.py finalize   --run asof_runs/my_adapter
python3 research.py run --adapter my_adapter.py --data prices.csv      # check, experiment and finalize
```

- Blocked unless the check reports no change.
- `target()` is tested the same way: if it uses rows further ahead than `HORIZON`, the run stops.
- The last 20% of labelled rows are the holdout. The rest is split into three walk-forward folds. A training row is used only if its label period ends before the scored period starts.
- A training-mean baseline and at most two candidates. The built-in ridge standardises with training rows only. Regression is compared on RMSE (MAE shown), classification on Brier score (accuracy and balanced accuracy shown).
- One instrument, one row per timestamp. Resample in `load_data`, not in `compute_features`.
- `finalize` scores the chosen configuration on the holdout. The result is recorded in `holdout_ledger.json` next to the run folders, keyed by the holdout outcomes. A different configuration, adapter or file for the same outcomes is refused. **This is a guard against accidents, not enforcement:** deleting the ledger or choosing another folder bypasses it.

No trading returns are simulated. A lower error, or a higher hit rate, is not profit.

## Agents

```bash
pip install -r requirements-agents.txt
ant auth login   # or set ANTHROPIC_API_KEY
python3 research.py run --adapter my_adapter.py --data prices.csv --live --budget 0.75
```

| Step | Kind | Does |
|---|---|---|
| Research proposer | LLM | Reads check results and development-period facts; proposes up to two ridge configurations |
| Experiment executor | code | Runs only configurations that pass an allowlist (`alpha`, feature subset, training window) |
| Independent reviewer | LLM | Challenges conclusions, citing recorded values; code compares each cited value |
| Coordinator | code | Orders the steps and writes the report |

Agents cannot change check findings, see the holdout or run code. A verified citation means the number matches the record, not that the reasoning is right.

**What is sent** to Anthropic: column names, row counts, cutoff timestamps, the check summary, per-feature correlations with the target on the first training window, and fold metrics. Not your code or price rows. The cap is reserved before each request. Without a credential, run without `--live`.

## Export

![A recorded agent review in the Research view](research-review.png)

Each run folder has `report.md` and `run.json` (load it in the app). Both include values from your data.
