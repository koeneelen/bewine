"""Minimal external collector: writes a day's listings for `bewine ingest`.

A real collector fetches the store's wine range however its owner likes and writes one JSON object
per line to incoming/<store>/<YYYY-MM-DD>.jsonl. The file must hold the store's whole range for that
day: wines missing from it are marked as gone. Field list: schema/listing.schema.json, docs/collectors.md.
Standard library only.
"""

import argparse
import json
from pathlib import Path

LISTINGS = [
    {   # required: store, sku, title, price_eur
        "store": "aldi", "sku": "1142", "title": "Chateauneuf-du-Pape AOP Cellier des Princes 75 cl",
        "price_eur": 16.99,             # what you pay for one unit as sold (one bottle, or the pack)
        "regular_price_eur": 17.99,     # price without the promo
        "volume_ml": 750, "wine_type": "red", "vintage": 2025, "in_stock": True,
        "promo_type": "amount", "promo_label": "21.12 - 27.12",
        "promo_start": "2026-12-21", "promo_end": "2026-12-27",
        "product_url": "https://www.aldi.be/...",
    },
    {   # "1+1 gratis": you must buy 2, each bottle effectively costs half
        "store": "aldi", "sku": "2001", "title": "Example Rioja Crianza 75 cl", "price_eur": 9.98,
        "regular_price_eur": 9.98, "volume_ml": 750, "wine_type": "red",
        "promo_type": "multibuy", "promo_label": "1+1 gratis", "promo_min_qty": 2,
        "effective_unit_price_eur": 4.99,
    },
]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="incoming/<store>/<YYYY-MM-DD>.jsonl")
    out = Path(ap.parse_args().out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in LISTINGS), encoding="utf-8")
