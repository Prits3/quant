# Verification of 0.9.0

Run on 28 December 2026 on macOS.

## Real provider failures and blind-spot checks (2026-12-28)

Against the live Anthropic API through the research review code:

| Failure | Observed |
|---|---|
| Rejected API key | 401 shown per step, $0 charged |
| Unknown model | 404 shown per step, $0 charged |
| Reply cut off (16-token limit) | "stopped early (max_tokens)", $0.012 |
| Request abandoned at a 0.3 s limit | timed out; counted at worst case ($0.11 of a $0.20 cap), so the next step was refused before sending |
| Normal request afterwards | completed |

In every case the code steps still ran and no key or response body reached the report. A rejected key was also run through the app's job path and the audit Agents tab. The run found a wrong number in the timeout message, since fixed (checked with a test, not another live call). Rate limits (429), overload (529) and server errors could not be triggered and remain tested only with scripted agents.

`ROW_STAMP = 'open'` and the column warnings are tested on generated data. They narrow, and do not close, those two blind spots. 138 Python tests passed; browser 93/93, 23/23, 60/60.

## 0.10.0 research workflow (2026-12-28)

| Command | Result |
|---|---|
| `.venv/bin/python -m unittest discover -s tests` (with pandas) | 133 passed |
| `python3 -m unittest discover -s tests` (no pandas) | 133 run, 1 skipped |
| `cd tests/browser && BROWSER_CHANNEL=chrome npm test` | 93/93 audit app, 23/23 research journey (scripted agents), 60/60 static demo |
| `python3 research.py demo` | three injected defects reported on synthetic stock, crypto and FX; trailing features not reported |

Live agents: `research.py run --live` on synthetic data, `claude-opus-5-6`, proposer and reviewer completed; $0.0417 of a $0.40 cap; all cited values matched the record. The recorded run is [sample-reviewed-run.json](examples/research/sample-reviewed-run.json). An earlier run of the same kind ($0.043) was replaced after a version change. No provider failure was exercised live; failures are tested with scripted agents.

Through the app's Research view, with live agents (`--agent-budget 0.40`): check, experiment, review and holdout completed in one browser session, $0.0379 for the review; the [recording](docs/walkthrough.gif) shows it. An earlier attempt ($0.0407) completed the review and then exposed a view that did not switch steps, fixed before the recording. A registered private project also ran its check through the app with its own interpreter.

Real integration (a private gold-futures forecaster; adapter not included): its production and research close-price feature functions, 178,920 values at 8 cutoffs on 1,257 stored daily closes, no change detected. Its driver joins and intraday features were not tested.

## Automated tests (no model calls)

99 Python tests passed (Python 3.15), including the Recorder and its guard rails, a user project with its own `audit.py`, the five runnable examples, log migration and the launcher. `python3 -m unittest discover -s tests` (with the optional packages in `requirements-agents.txt` installed for the agent tests).

## Browser checks (scripted agents)

Installed Google Chrome, headless: `cd tests/browser && BROWSER_CHANNEL=chrome npm test`. Local app: 89 passed, including upload, validation errors, sample, rerun, outdated results after a setting changes, every export, the memo, finding selection, agent start, failure, retry and cancel, the four pipeline examples with their provenance fields, and a 375 px width. Static demo: 36 passed.

## Controlled measurement (synthetic)

`python3 tools/measure.py` on an Apple M5: 300,000 rows with 18,189 injected late or unknown cases (others clean, including arrival exactly at the cutoff and mixed UTC offsets): 0 false findings, 0 missed, 3 s for audit and reports. 99,000 rows: 0.9 s. Recording adds about 0.3 ms per decision with three small inputs. The faults are injected by the same project, so this shows the engine does what it defines; it says nothing about real pipelines. In real use, a freshness threshold that does not suit a feed will raise STALE_DATA rows that are not problems.

## One real pipeline

The gold-prediction project's selection log (hourly scheduled forecasts from 28 December 2026) was audited from the command line. Its arrival times were observed by that project when data arrived. A result of "no listed issue" covers only those rows and only timing.

## Agent review with a real provider

One run on 0.8.0 (agent code unchanged since) through the app's screen, on the synthetic 8-row sample (`claude-opus-5-6`): three specialists, the independent reviewer and the coordinator completed, $0.2333 of a $1.00 cap. It produced 15 claims citing 46 cells; a separate script found every cell equal to the file, and the reviewer marked all 15 supported. Markdown and JSON reports were exported. No failure, retry, cancellation or disagreement occurred, so those remain covered only by stand-ins. **One run is not an evaluation of agent accuracy**, and the reviewer is the same model as the specialists. The browser checks above use scripted stand-ins, which are labelled as such on screen.

## Not verified

- Any market or pipeline other than the one above with real records. The pipeline examples are synthetic.
- Training-pipeline properties beyond feature availability (see the README).
- CI and Pages workflows have never run; nothing is pushed or deployed.
- Safari, Firefox, real phones, screen readers, Windows, Linux, spreadsheet software.
- Whether readers find the memo useful.
