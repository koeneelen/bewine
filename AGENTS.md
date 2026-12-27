# AGENTS.md

This is the public `bewine` repository (Belgian supermarket wine vs Vivino). Never commit secrets, API keys, personal paths, receipts, or generated `sites/*/data/*.json` outputs.

Never add code that disguises automation or gets past bot protection (TLS impersonation, challenge solving, proxy rotation, spoofed app User-Agents). Stores that block bots are delivered by their owners as external collectors through `bewine ingest`.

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
