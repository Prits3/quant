# AsOf: could your model actually know that?

A small local tool for quantitative research data: it checks whether each feature version a model used was available by the time of its decision, and exports row-level evidence.

- Flags late revisions, unknown or ambiguous timestamps, stale or duplicate selections and conflicting decision cutoffs.
- Web interface and command line with JSON and CSV reports; spreadsheet formula injection is neutralised.
- Python standard library and plain HTML/CSS/JavaScript.
- 41 automated tests, plus 36 scripted checks in Chrome.

Scope: tested on synthetic data only. It checks supplied metadata, does not certify a backtest, and demand has not been validated.
