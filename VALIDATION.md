# Verification of 0.3.0

Run on 27 December 2026 on macOS. All audit data was synthetic.

## Automated tests

47 tests passed on Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15. They cover delayed revisions, legitimate future forecast targets, missing provenance, timezones and DST, invalid CSV and HTTP input, export completeness, spreadsheet escaping, CLI exit codes, loopback binding, origin/host checks, the logging example, and that committed reports and `site/` match the current engine and page.

## Browser checks

Google Chrome 159, headless, Playwright, also repeated from a fresh clone.

- Local app (`tests/browser/local.js`): 52 passed. Workflow stage states for success, findings, unknown metadata, failed input and changed settings or data; activity entries; guided evidence, upload, settings and reruns, outdated-result state, downloads, search and filter, keyboard selection, invalid input, uploaded markup shown as text, 700-finding display limit, mobile width, console, no external requests.
- Static demo (`tests/browser/static.js`): 34 passed, over HTTP under a subpath and from disk. No upload or run controls, downloads identical to engine output, only static GET requests.

The only console errors in the local run are Chrome's "400 (Bad Request)" entries for deliberately invalid uploads.

## Size check

100,000 flagged rows: CLI 0.7 s, about 370 MB peak memory, 53 MB JSON; browser audit and first render about 1 s. One run on one machine, not a benchmark.

## Not verified

- **The CI and Pages workflows have never run.** The repository has not been pushed.
- The static demo is not deployed.
- Safari, Firefox, physical phones, screen readers, Windows and Linux.
- Opening the CSV export in spreadsheet software.
- Real data. No pipeline inspected recorded observed availability times for its inputs, so there is no adapter.
- Usefulness to researchers, and demand.
