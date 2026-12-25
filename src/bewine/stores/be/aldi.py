"""Aldi Belgium: product tiles are server-rendered on the wine category pages."""

from __future__ import annotations

import re
import time
from datetime import date

from bewine.stores.be.common import get, is_alcohol_free, pack_count, parse_volume_ml, strip_tags

BASE = "https://www.aldi.be/"
PAGES = {  # path -> wine_type (None: the seasonal page mixes types; a typed page wins)
    "producten/wijn/rode-wijn.html": "red",
    "producten/wijn/witte-wijn.html": "white",
    "producten/wijn/rosewijn.html": "rose",
    "producten/wijn/bubbels.html": "sparkling",
    "producten/eindejaarsassortiment/wijn.html": None,
}
_DATES = re.compile(r"(\d{1,2})\.(\d{1,2})\s*-\s*(\d{1,2})\.(\d{1,2})")


def _field(tile: str, testid: str) -> str:
    m = re.search(r'data-testid="%s"[^>]*>(.*?)</(?:span|h2|p|div)>' % testid, tile, re.S)
    return strip_tags(m[1]) if m else ""


def _money(s: str) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", s)
    return float(m[0].replace(",", ".")) if m else None


def parse_dates(text: str, today: date) -> tuple[str, str] | None:
    """'21.12 - 27.12' -> ISO dates; the year is chosen so the range lies near `today`."""
    m = _DATES.search(text)
    if not m:
        return None
    d1, m1, d2, m2 = map(int, m.groups())
    y1 = today.year - 1 if m1 > today.month + 6 else today.year + 1 if m1 < today.month - 6 else today.year
    y2 = y1 + 1 if m2 < m1 else y1
    return f"{y1}-{m1:02d}-{d1:02d}", f"{y2}-{m2:02d}-{d2:02d}"


def parse_tiles(page: str, wine_type: str | None, *, today: date | None = None) -> list[dict]:
    today = today or date.today()
    out = []
    for tile in re.split(r'(?=<div class="product-tile" )', page)[1:]:
        url = re.search(r'href="(https://www\.aldi\.be/product/[^"]+?\.html)"', tile)
        price = _money(_field(tile, "tag-current-price-amount"))
        title = _field(tile, "product-name")
        if not url or not price or not title:
            continue
        unit = _field(tile, "tag-sales-unit")
        was = _money(_field(tile, "tag-cross-price-label"))
        rec = {
            "store": "aldi",
            "sku": url[1].rsplit("-", 1)[-1].removesuffix(".html"),
            "title": title,
            "price_eur": price,
            "regular_price_eur": was if was and was > price else price,
            "product_url": url[1],
            "is_alcohol_free": is_alcohol_free(title),
            "in_stock": True,
        }
        if brand := _field(tile, "brand-name"):
            rec["brand"] = brand
        if unit:
            rec["size"] = unit
        if vol := parse_volume_ml(unit or title):
            rec["volume_ml"] = vol
        if (n := pack_count(unit)) > 1:
            rec["effective_unit_price_eur"] = round(price / n, 2)
        if wine_type:
            rec["wine_type"] = wine_type
        if img := re.search(r'src="(https://[^"?]+\.(?:jpg|jpeg|png|webp))', tile):
            rec["image_url"] = img[1]
        if was and was > price:
            rec["promo_type"] = "amount"
            rec["promo_label"] = _field(tile, "tag-promo-label") or f"-{was - price:.2f}"
            flags = " ".join(strip_tags(f) for f in re.findall(r'class="flag[^"]*"[^>]*>(.*?)</span></span>', tile, re.S))
            if dates := parse_dates(flags, today):
                rec["promo_start"], rec["promo_end"] = dates
        out.append(rec)
    return out


def collect() -> list[dict]:
    out: dict[str, dict] = {}
    for path, wine_type in PAGES.items():
        for page in range(1, 20):
            new = 0
            for rec in parse_tiles(get(f"{BASE}{path}?page={page}"), wine_type):
                if rec["sku"] not in out:
                    out[rec["sku"]] = rec
                    new += 1
                elif wine_type and "wine_type" not in out[rec["sku"]]:
                    out[rec["sku"]]["wine_type"] = wine_type
            if not new:
                break
            time.sleep(1)
    return list(out.values())
