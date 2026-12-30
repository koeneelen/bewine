# AGENTS.md

This is the public `bewine` repository (Belgian supermarket wine vs Vivino). Never commit secrets, API keys, personal paths, receipts, or generated `sites/*/data/*.json` outputs.

Collectors read only public price pages, at most one pass a day. Where a store rejects a plain Python client, a collector may send a real browser's headers and TLS fingerprint (`CHROME_HEADERS`, `get_json_browser`) to read those same public pages. Do not add logins or credential use, captcha/challenge solving, or proxy/IP rotation to dodge an IP ban — a store that blocks the servers' IP outright is left out (Colruyt was dropped for this), or run from an ordinary connection via `bewine ingest`, not worked around.

## Repo layout

- `src/bewine/delta.py`: immutable daily delta JSONL store (`data/listings/YYYY/YYYY-MM-DD.jsonl` and `data/matches/YYYY/YYYY-MM-DD.jsonl`).
- `src/bewine/stores/`: Belgian store registry and collectors.
- `src/bewine/ratings/`: Vivino public Algolia search + batch rating refresh.
- `src/bewine/classify.py`: OpenAI-compatible LLM classifier for unseen/changed wine SKUs.
- `src/bewine/export_wine.py`: builds static frontend JSON from replayed delta history.
- `sites/bewine/`: static frontend.

## Frontend contract

- Keep all non-colour geometry tokens (`--text-*`, `--radius-*`, `--space-*`, `--control-h`) in `sites/bewine/shared/base.css`.
- Keep site colours and shadows only in `sites/bewine/styles/tokens.css`.
- Keep middots (`·`) and bullets (`•`) out of site HTML/CSS/JS and generated metadata fields.

## Required checks

```sh
python -m pytest
bewine build
python scripts/check_tokens.py
node --test sites/bewine/test/core.test.mjs sites/bewine/test/explore.test.mjs sites/bewine/test/xlsx.test.mjs
```
