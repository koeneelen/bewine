# Adding a store collector

bewine gets each store's wine range in one of two ways. Both produce the same **listing record**.

## 1. A collector inside bewine (mode `auto`)

For stores whose website answers plain, honest HTTP requests.

1. Add `src/bewine/stores/be/<store>.py` with `collect() -> list[dict]` returning listing records.
2. Register it in `src/bewine/stores/registry.py` with `mode="auto"` and `module="bewine.stores.be.<store>"`.
3. `bewine collect --store <store>` (or `--mode auto` for all of them) writes today's listings.

Use the User-Agent `bewine/0.1 (+<repo url>)`. Do not add code that disguises automation or gets past
bot protection: that kind of collector is not accepted here.

## 2. Drop-in files (mode `external`)

For everything else. Run your own collector wherever you like and write one JSON object per line to:

```
incoming/<store>/<YYYY-MM-DD>.jsonl
```

then run `bewine ingest`. Every line is checked against `schema/listing.schema.json`:

- Bad lines are reported with file and line number and skipped; the good lines go in.
- **A file is the store's whole range for that day.** Wines that were there before and are missing from
  the file are marked gone. A file that is empty or less than half of the previous count is skipped
  entirely (the shrink guard), so a broken scrape can't wipe a store.
- Ingested files move to `incoming/_done/<store>/`. Ingesting the same file twice on one day changes nothing.

`examples/collector_example.py` writes a valid file to start from.

## The listing record

Required: `store`, `sku`, `title`, `price_eur`. Everything else is optional; send what the store shows.

| Field | Type | Meaning |
|---|---|---|
| `store` | registry id | `aldi`, `lidl`, `ah`, `colruyt`, `delhaize`, `carrefour` |
| `sku` | string | the store's own product id, stable across days |
| `title` | string | product name as shown |
| `brand` | string | |
| `wine_type` | `red` `white` `rose` `sparkling` `sweet` `fortified` `other` | |
| `is_alcohol_free` | bool | |
| `size` | string | as shown, e.g. `75 cl`, `2 x 75 cl` |
| `volume_ml` | int > 0 | total volume of what `price_eur` buys |
| `price_eur` | number > 0 | price of one unit as sold, promo included when it applies to one unit |
| `regular_price_eur` | number > 0 | price without any promo |
| `in_stock` | bool | |
| `branch_id`, `branch_name` | string | when the data is for one shop (Colruyt) |
| `vintage` | int 1900-2100 | year on the bottle, when the store says |
| `country`, `region`, `grape` | string | as the store says |
| `abv` | number | |
| `image_url`, `product_url` | string | |
| `promo_type` | `multibuy` `percent` `amount` `price` `volume_price` | |
| `promo_label` | string | the promo text as shown, e.g. `1+1 gratis` |
| `promo_min_qty` | int ≥ 1 | how many you must buy for the promo |
| `effective_unit_price_eur` | number > 0 | price per unit when you buy `promo_min_qty` |
| `promo_start`, `promo_end` | `YYYY-MM-DD` | |
| `promo_card_required` | bool | needs a loyalty card |
| `promo_counted` | bool | `false` for promos nobody would use as a wine buyer, e.g. Carrefour "-10% voor 24" |

Example: "1+1 gratis" on a €9.98 bottle → `price_eur: 9.98`, `promo_type: "multibuy"`,
`promo_min_qty: 2`, `effective_unit_price_eur: 4.99`.

## Notes on the external stores (found 2026-12-25)

| Store | Where the data is |
|---|---|
| Albert Heijn BE | web shop answers 403 to plain HTTP, but the AH API at `api.ah.be` with `X-Application: AHBEWEBSHOP` returns Belgian prices; built in (`stores/be/ah.py`, see `docs/notes/ah-belgium.md`). |
| Colruyt | `apip.colruyt.be ... product-search-prs`, needs the page's API key and cookies; per shop via `placeId`. |
| Delhaize | Akamai-protected; GraphQL `GetCategoryProductSearch` from inside the page. |
| Carrefour BE | SFCC `Search-ShowAjax?cgid=ros016009` (wine) and `ros016010` (bubbles) from inside the page. |
