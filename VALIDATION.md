# Verification of 0.7.0

Run on 27 December 2026 on macOS. All audit data was synthetic.

## Automated tests (no model calls)

76 tests passed (Python 3.15), including memo tests for linked statements, escaping of uploaded text and bounded size on large files. Agent cases: deliberate leakage, clean data, missing metadata, fabricated citations, overclaiming, disagreement, provider failure and retry, cancellation, a silent model, budget refusal, tool limits, parallel specialists, reviewer ordering, consent and origin checks.

## Browser checks (scripted agents)

Google Chrome 159, headless. Local app: 76 passed, including upload, sample, rerun, every export, finding selection, the drawer, agent start, failure, retry and cancel, the sample fitting at 1440×900, and a 375 px width. Static demo: 36 passed. The sample memo prints as one page of summary plus one page of rows (Chrome, A4).

Screenshots inspected by eye: initial screen, completed sample with evidence open, running and completed live agent review, reports, narrow layout.

## Live agent run (claude-opus-5-6)

One run of the 8-row sample through the 0.5.0 screen (not repeated for 0.7.0): all five agents completed in about 30 s, $0.246. It predates the last change, which clears the consent tick on a new dataset. Earlier runs of the same agent code (0.4.0): 200 rows with 80 flagged, $0.45; a cancelled run stopped in 0.1 s. These are a few runs on synthetic data: **they are not an evaluation of agent accuracy**, and the reviewer is the same model as the specialists.

## Not verified

- Whether readers find the memo useful or clear; no one outside the build has read it.
- A live provider failure or a live disagreement (both are covered only with stand-ins).
- Whether agent claims help a researcher find real problems.
- CI and Pages workflows have never run; nothing is pushed or deployed.
- Safari, Firefox, real phones, screen readers, Windows, Linux, spreadsheet software.
- Real data. No pipeline inspected recorded observed availability times.
