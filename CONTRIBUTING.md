# Contributing

Use synthetic documents only. Never commit real books, proprietary datasets, or private evaluation splits.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install . pytest
pytest -q
```

Submit contributions under Apache-2.0.
