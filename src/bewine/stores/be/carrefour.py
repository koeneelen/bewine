"""Carrefour Belgium: the webshop's own SFCC storefront — the rendered category pages carry every
product tile's data as an inline JSON blob, so no headless browser is needed. The CDN rejects a
plain Python client, so pages are fetched with a current-Chrome header set (CHROME_HEADERS).

Each product tile (`div.product.js-product`) embeds a `data-select-item-event-object` attribute
whose JSON has `item_id`, `item_name`, `item_brand`, `price`, `stock_status` — the same data the
page shows. The visible price lives in `<span class="value" content="6.19" />` inside
`div.price`, and a promo tag (`span.promo-tag-text` + `p.promo-validity-date`) describes any deal.

Wine lives under four category pages:
  /nl/dranken/wijnen/rode-wijn               red
  /nl/dranken/wijnen/witte-wijn              white
  /nl/dranken/wijnen/rose                    rosé
  /nl/dranken/schuimwijnen-en-champagnes     sparkling (not under /wijnen)
Pagination is `?p=N`, 36 products per page, no overlap between pages.

Carrefour shows a single current price per tile (no separate strikethrough regular price on the
category grid), and `item_brand` is the country of origin ("België", "Frankrijk", ...), not the
producer: a brand made only of country/generic words is left out, so matching doesn't take it for a producer.
"-10% voor 24" is a standing case discount on nearly the whole range: recorded with promo_counted false.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
from collections.abc import Iterator

from bewine.match_rules import is_appellation_only
from bewine.stores.be.common import CHROME_HEADERS, effective_price, get, is_alcohol_free, multibuy_deal, parse_volume_ml

BASE = "https://www.carrefour.be/"
PAGES = {  # path -> wine_type; /nl/dranken/wijnen itself is exactly red + white + rosé, so it isn't read
    "nl/dranken/wijnen/rode-wijn": "red",
    "nl/dranken/wijnen/witte-wijn": "white",
    "nl/dranken/wijnen/rose": "rose",
    "nl/dranken/schuimwijnen-en-champagnes": "sparkling",
}
_PAGE_SIZE = 36
_SLEEP = 1.0
_BLOCK_WAITS = (30, 90)  # seconds; the CDN answers 403 on some runs, so wait and ask again, twice per run

# a product tile is one `div.product.js-product` block; the JSON we need is in its attributes
_TILE = re.compile(r'<div class="product js-product" data-pid="(\d+)">(.*?)(?=<div class="product js-product" |$)', re.S)
_ITEM_JSON = re.compile(r'data-select-item-event-object="([^"]+)"')
_PROMO_TEXT = re.compile(r'<span class="promo-tag-text">([^<]+)</span>')
_PROMO_END = re.compile(r'Aanbieding geldig t\.e\.m\.\s*(\d{2})/(\d{2})/(\d{4})')
_IMG = re.compile(r'<img class="tile-image[^"]*"\s+[^>]*src="(https://[^"]+)"')
_PDP = re.compile(r'href="(/nl/[^"]+\.html)"')


def _item_json(tile: str) -> dict | None:
    """The tile's `data-select-item-event-object` JSON (id/name/brand/price/stock), or None."""
    m = _ITEM_JSON.search(tile)
    if not m:
        return None
    try:
        data = json.loads(html.unescape(m[1]))
    except (json.JSONDecodeError, ValueError):
        return None
    items = (data.get("ecommerce") or {}).get("items") or []
    return items[0] if items else None


def _promo(tile: str, price: float) -> dict:
    """Map the tile's promo tag to the listing promo schema (label, end date, multibuy price)."""
    out: dict = {}
    label = html.unescape(m[1]).strip() if (m := _PROMO_TEXT.search(tile)) else ""
    if not label:
        return out
    out["promo_label"] = label
    if deal := multibuy_deal(label):
        out.update(promo_type="multibuy", promo_min_qty=deal[0],
                   effective_unit_price_eur=effective_price(price, "multibuy", deal[0], label))
    elif m := re.search(r"-\s*\d+\s*%\s*voor\s*(\d+)", label, re.I):
        # "-10% voor 24": a standing discount when buying a case, not this week's offer
        out.update(promo_type="percent", promo_min_qty=int(m[1]), promo_counted=False)
    elif "%" in label:
        out["promo_type"] = "percent"
    else:
        out["promo_type"] = "amount"
    if m := _PROMO_END.search(tile):
        d, mo, y = m.groups()
        out["promo_end"] = f"{y}-{mo}-{d}"
    return out


def parse_tiles(page: str, wine_type: str | None) -> list[dict]:
    """One category page -> listing records for its product tiles."""
    out: list[dict] = []
    for pid, tile in _TILE.findall(page):
        item = _item_json(tile)
        if not item:
            continue
        title = (item.get("item_name") or "").strip()
        price = item.get("price")
        if not title or not isinstance(price, (int, float)) or price <= 0:
            continue
        rec: dict = {"store": "carrefour", "sku": str(item.get("item_id") or pid), "title": title,
                     "price_eur": float(price),
                     "is_alcohol_free": is_alcohol_free(title),
                     "in_stock": item.get("stock_status") == "available"}
        brand = html.unescape(item.get("item_brand") or "").strip()
        if brand and not is_appellation_only("", brand):  # "België", "Frankrijk": a country, not a producer
            rec["brand"] = brand
        if url := _PDP.search(tile):
            rec["product_url"] = urllib.parse.urljoin(BASE, url[1])
        if img := _IMG.search(tile):
            rec["image_url"] = img[1]
        if (ml := parse_volume_ml(title)):
            rec["volume_ml"] = ml
        if wine_type:
            rec["wine_type"] = wine_type
        rec.update(_promo(tile, float(price)))
        out.append(rec)
    return out


def _fetch(url: str, waits: Iterator[float]) -> str:
    while True:
        try:
            return get(url, headers=CHROME_HEADERS)
        except urllib.error.HTTPError as e:
            wait = next(waits, None) if e.code == 403 else None
            if wait is None:
                raise
            time.sleep(wait)


def collect() -> list[dict]:
    """The whole Belgian Carrefour wine assortment across the wine category pages."""
    out: dict[str, dict] = {}
    waits = iter(_BLOCK_WAITS)
    for path, wine_type in PAGES.items():
        for page in range(1, 20):
            try:
                body = _fetch(f"{BASE}{path}?p={page}", waits)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    break
                raise
            recs = parse_tiles(body, wine_type)
            for rec in recs:
                if rec["sku"] not in out:
                    out[rec["sku"]] = rec
                elif wine_type and "wine_type" not in out[rec["sku"]]:
                    out[rec["sku"]]["wine_type"] = wine_type
            if len(recs) < _PAGE_SIZE:  # a short page is the last one (count tiles, not new ones)
                break
            time.sleep(_SLEEP)
    return list(out.values())