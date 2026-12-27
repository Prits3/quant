# Verification of v0.2.0

Run on 27 December 2026, macOS. All data used was synthetic.

## Automated tests

41 tests passed on Python 3.15.3 and on Python 3.10.20 (the 17 original core tests, unchanged, plus 24 new ones).

New coverage: stray quotes, oversized fields, out-of-range and unusual timestamps, line endings, size and row limits, bad settings, CSV formula escaping, export completeness, CLI exit codes, loopback binding, host/origin rejection, invalid HTTP uploads, and committed example reports matching current output.

## Browser checks

36 scripted checks passed in Google Chrome 159 (headless, Playwright) at 1366x900 and 375x780: demo and clean samples, own-file upload, settings change and rerun, JSON/CSV/template downloads, search and filter, keyboard selection, empty, invalid and non-UTF-8 input, markup in uploaded text rendering as text, 700-finding display limit with complete exports, sticky header, no mobile page overflow, no external requests.

Console: no errors or warnings except Chrome's own "400 (Bad Request)" entries for the three deliberately invalid uploads.

Screenshots in `screenshots/` were also inspected by eye; that found mid-word wrapping on mobile, which was fixed.

The browser script is not part of the repository because it needs Node and Playwright.

## Size check

100,000 rows, all flagged (5.8 MB CSV): CLI 0.7 s with about 420 MB peak memory and a 70 MB JSON report; browser audit and first render 1.5 s. One run on one machine, not a benchmark.

## Fixed since v0.1.0

- A stray quote could silently absorb later rows, so a late revision was reported clean.
- Out-of-range timestamps and oversized fields crashed with a traceback.
- Sub-microsecond lateness and non-standard date/time separators were accepted.
- Old Mac line endings were rejected.
- An empty buffer field in the browser was silently treated as 0.
- A CLI output write failure exited 1, the same code as "findings".
- Non-UTF-8 uploads were silently decoded with replacement characters.

## Not verified

- Safari, Firefox, physical mobile devices and screen readers.
- Opening the CSV export in Excel or other spreadsheet software.
- Windows and Linux.
- Real data: no trading logs with historical availability timestamps were available, so no adapter was built.
- Usefulness to researchers, and demand.
