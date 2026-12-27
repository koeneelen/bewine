# Static site

`sites/bewine/` is a zero-build-step static site (vanilla JS modules, no bundler).

- `index.html` + `src/app.js`: the price vs rating chart and best-value table.
- `explore.html` + `src/explore.js`: every listing with filters, sorting, shareable URLs and Excel/CSV download.
- `src/core.js`, `src/explore-core.js`, `src/xlsx.js`: pure logic, unit-tested in `test/`.
- `shared/`: chart, table, picker and saved-wines renderers plus `base.css`.

## Build and preview

Generated JSON under `sites/bewine/data/` is gitignored and built from `data/`:

```sh
bewine build
bewine serve --port 8000
```

## Contract rules

Validated by `python scripts/check_tokens.py`:

1. Geometry tokens (`--text-*`, `--radius-*`, `--space-*`, `--control-h`) live only in `sites/bewine/shared/base.css`.
2. Colours and shadows (`#hex`, `rgb()`, `rgba()`) live only in `sites/bewine/styles/tokens.css`.
3. No middot or bullet separators (`·`, `•`) in site source or generated metadata fields.
