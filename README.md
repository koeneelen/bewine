# bewine

Belgian supermarket wines, rated on Vivino. bewine collects the wine ranges of Belgian supermarkets
(Aldi, Lidl, Colruyt, Delhaize, Carrefour, Albert Heijn), matches each bottle to Vivino, and shows
price against rating on one chart so you can find the good bottles in a big aisle.

It is a Belgium-only fork of [Albert Wine](https://github.com/joshp123/albertwine) by Josh Palmer
(MIT). The pipeline, delta store and chart come from there.

Prices and stock come from each store's website. Your local store's shelf may not have every bottle.

## Quickstart

```sh
git clone <this repo> bewine
cd bewine
python -m venv .venv
.venv\Scripts\activate        # Windows; on Linux/macOS: . .venv/bin/activate
pip install -e ".[dev]"
bewine build
bewine serve --port 8000
```

## Adding a store

Stores either run inside bewine (a Python module with `collect()`) or deliver JSONL files that
`bewine ingest` validates. See [docs/collectors.md](docs/collectors.md).

## License and data

Code: MIT (see `LICENSE`, original copyright kept). Store data and ratings belong to their owners;
this project only links to them.
