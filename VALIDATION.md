# Verification of 0.8.0

Run on 28 December 2026 on macOS.

## Automated tests (no model calls)

84 Python tests passed (Python 3.15). `python3 -m unittest discover -s tests` (with the optional packages in `requirements-agents.txt` installed for the agent tests).

## Browser checks (scripted agents)

Installed Google Chrome, headless: `cd tests/browser && BROWSER_CHANNEL=chrome npm test`. Local app: 89 passed, including upload, validation errors, sample, rerun, outdated results after a setting changes, every export, the memo, finding selection, agent start, failure, retry and cancel, the four pipeline examples with their provenance fields, and a 375 px width. Static demo: 36 passed.

## One real pipeline

The gold-prediction project's selection log (hourly scheduled forecasts from 28 December 2026) was audited from the command line. Its arrival times were observed by that project when data arrived. A result of "no listed issue" covers only those rows and only timing.

## Agent review with a real provider

Not run for 0.8.0. The last real run was on 0.5.0: the 8-row synthetic sample, all five agents completed in about 30 s, $0.246 (`claude-opus-5-6`). **These few runs are not an evaluation of agent accuracy.** Everything in the browser checks above uses scripted stand-ins, which are labelled as such on screen.

## Not verified

- Any market or pipeline other than the one above with real records. The pipeline examples are synthetic.
- Training-pipeline properties beyond feature availability (see the README).
- CI and Pages workflows have never run; nothing is pushed or deployed.
- Safari, Firefox, real phones, screen readers, Windows, Linux, spreadsheet software.
- Whether readers find the memo useful.
