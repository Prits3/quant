# Verification of 0.4.0

Run on 27 December 2026 on macOS. All audit data was synthetic.

## Automated tests (no model calls)

68 tests passed. Agent cases: deliberate leakage, clean data, missing metadata, fabricated citations, overclaiming, disagreement, provider failure and retry, cancellation, a silent model, budget refusal, tool limits, parallel specialists, reviewer ordering, consent and origin checks.

## Browser checks (scripted agents)

Google Chrome 159, headless. Local app: 63 passed, including the agent board, failure, retry, cancel, assessments and both exports. Static demo: 34 passed.

## Live agent runs (claude-opus-5-6)

| Run | Result | Cost |
|---|---|---|
| 8-row sample, three times (script, browser, recording) | Completed in about 30 s; engine counts unchanged | $0.24-0.25 each |
| 200 rows, 80 flagged | Completed; agents read 60 rows | $0.45 |
| Cancel during a run | Stopped in 0.1 s | charged at most $0.53 |

In the two 8-row runs inspected, citations matched the file. These are a few runs on synthetic data: **they are not an evaluation of agent accuracy**, and the reviewer is the same model as the specialists.

## Not verified

- A live provider failure or a live disagreement (both are covered only with stand-ins).
- Whether agent claims help a researcher find real problems.
- CI and Pages workflows have never run; nothing is pushed or deployed.
- Safari, Firefox, phones, screen readers, Windows, Linux, spreadsheet software.
- Real data. No pipeline inspected recorded observed availability times.
