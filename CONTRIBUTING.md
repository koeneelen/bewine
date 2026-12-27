# Contributing

Contributions are welcome: store collector fixes, new Belgian retailers, better wine matching and frontend
improvements.

## Local setup

```sh
python -m venv .venv
.venv\Scripts\activate        # Windows; on Linux/macOS: . .venv/bin/activate
pip install -e ".[dev]"
bewine build
bewine serve --port 8000
```

## Before opening a pull request

```sh
pytest
bewine build
python scripts/check_tokens.py
node --test sites/bewine/test/core.test.mjs sites/bewine/test/explore.test.mjs sites/bewine/test/xlsx.test.mjs
```

## Adding or fixing a store

1. Built-in collectors live in `src/bewine/stores/be/<store>.py`, use the Python standard library, and are
   registered in `src/bewine/stores/registry.py`. See `docs/collectors.md`.
2. A store whose website blocks automated requests is delivered as an external collector: write JSONL files to
   `incoming/<store>/` and run `bewine ingest`. Never add code that disguises automation or gets past bot
   protection.
3. Never commit built `sites/*/data/*.json`, caches, credentials, personal paths or raw HTML dumps (small test
   fixtures under `tests/fixtures/` are fine).
4. Keep geometry tokens in `sites/bewine/shared/base.css`, colours in `sites/bewine/styles/tokens.css`, and
   avoid middot (`·`) separators in UI source or generated metadata fields.
