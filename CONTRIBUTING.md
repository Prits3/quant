# Contributing

Thanks for looking. quant is a small local research tool: it checks Python trading pipelines for future-data dependencies and data-timing problems. The most useful contribution right now is **connecting your own feature function and saying where you got stuck**.

## Quick start

```bash
git clone https://github.com/Prits3/quant.git
cd quant
python3 research.py demo                     # synthetic examples, no packages needed
python3 -m unittest discover -s tests        # Python 3.10 or newer
```

Browser tests are optional and need Node:

```bash
cd tests/browser && npm ci && npx playwright install chromium && npm test
```

## Ways to help

- **A leak the check misses or a false finding.** Please include a small adapter and synthetic data that reproduce it.
- **An adapter for a common setup** (pandas, Polars, a feature store).
- **Docs** and **bug reports**.

## Before you open a pull request

1. The Python tests pass. If you changed the page, run the browser tests and `python3 tools/build_demo.py`.
2. New behaviour has a test. Tests use scripted agents and never call a model.
3. Never invent or infer availability timestamps. Missing information stays unknown.
4. Claim only what you observed. A clean check is not proof that there is no leakage.
5. No credentials, private data, real trading records or personal paths in code, fixtures or screenshots.
6. Keep the core free of required packages and the change focused.

## Licence

Contributions are accepted under the [MIT licence](LICENSE). By contributing you confirm the work is yours to give.

## Conduct

Be kind and assume good faith.
