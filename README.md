# bewine

**Belgian supermarket wines, rated on Vivino.** Find the good bottles in a big aisle.

**Live:** https://koeneelen.github.io/bewine/

bewine collects the wine ranges of Belgian supermarkets, matches each bottle to its Vivino rating, and shows
price against rating so the best value stands out. Prices are refreshed every morning.

Stores: Delhaize, Colruyt, Carrefour, Albert Heijn (Belgium), Aldi, Lidl.

## What you can do

- **Chart:** every rated wine as a dot (price vs Vivino rating) with the best-value line. Pick red, white, rosé
  or sparkling, a price band, country, grape or flavour, and the shops you go to.
- **Promos:** this week's and next week's promotions are marked. Multibuys ("1+1 gratis", "-25% vanaf 6") are
  placed at their per-bottle deal price; the shelf price is shown next to it.
- **Explore:** every listing at every store in one table: filter by store, colour, promo, rating, number of
  ratings, price, country and grape; sort any column; share the exact view as a link.
- **Download:** the current view as an Excel file (filters, frozen header, colour scales, links) or CSV.
- **Raw data:** `data/wines-all.json` and `data/summary.json` on the site, described in `llms.txt`.

Each store's data date is shown on the site; a store older than two days is highlighted.

## How it works

```
stores ──collect──▶ data/listings (daily deltas, in git)
                         │
                     classify ──▶ data/matches (Vivino match per listing, LLM-assisted)
                         │
                  refresh-ratings
                         │
                       build ──▶ sites/bewine/data/*.json ──▶ GitHub Pages
```

- Python 3.12, standard library only for the pipeline. Vanilla JS site, no build step.
- `.github/workflows/daily.yml` runs `bewine run --commit` every morning, commits the day's data to `main` and
  publishes the site to the `gh-pages` branch. Matching uses GitHub Models (free with the workflow token).
- A store that blocks automated requests can be collected elsewhere and dropped in with `bewine ingest`
  (see `docs/collectors.md`). bewine never disguises automation or works around bot protection.

## Run it locally

```sh
git clone https://github.com/koeneelen/bewine
cd bewine
python -m venv .venv
.venv\Scripts\activate        # Windows; on Linux/macOS: . .venv/bin/activate
pip install -e ".[dev]"
bewine build
bewine serve --port 8000
```

`bewine collect` scrapes the stores, `bewine run` does the whole daily pipeline. Contributing: see
`CONTRIBUTING.md`.

## Caveats

Prices and stock come from each store's website; your local shop may not stock every bottle. Ratings are
matched by name and can occasionally be wrong.

## Credits and license

A Belgian fork of [Albert Wine](https://github.com/joshp123/albertwine) by Josh Palmer: the pipeline, delta
store and chart come from there. Code: MIT (see `LICENSE`, original copyright kept). Store data and ratings
belong to their owners; this project only links to them.
