"""Lidl Belgium: only the current in-store promos are online, as JSON in the search results grid."""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from bewine.stores.be.common import get, is_alcohol_free, parse_volume_ml

SEARCH = "https://www.lidl.be/q/nl-BE/search?"
TERMS = ["wijn", "rode wijn", "witte wijn", "rosé", "bubbels", "mousserende wijn", "cava", "prosecco",
         "champagne", "crémant", "bordeaux", "rioja", "chianti", "primitivo", "porto", "dessertwijn",
         "sauvignon", "chardonnay", "merlot", "cabernet", "pinot", "shiraz", "malbec", "côtes du rhône"]
_TYPES = [(r"rode wijn", "red"), (r"witte wijn", "white"), (r"\bros[ée]\b", "rose"),
          (r"mousserend|champagne|prosecco|cava|cr[ée]mant|schuimwijn", "sparkling"),
          (r"port|sherry", "fortified"), (r"dessert", "sweet")]
_WINE_CAT = re.compile(r"wijn|prosecco|champagne|cava|cr[ée]mant|port|sherry|schuimwijn", re.I)
_EUR = r"€\s*(\d+(?:,\d+)?)"
_TZ = ZoneInfo("Europe/Brussels")


def _f(s: str) -> float:
    return float(s.replace(",", "."))


def _per(total: float, n: int) -> float:
    return float((Decimal(str(total)) / n).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _day(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, _TZ).strftime("%Y-%m-%d") if ts else None


def to_listing(it: dict) -> dict | None:
    cat = (it.get("keyfacts") or {}).get("wonCategoryPrimary") or ""
    leaf = cat.split("/")[-1]
    if "Wijn, bier" not in cat or not _WINE_CAT.search(leaf) or "Geesten" in cat:
        return None
    desc = (it.get("keyfacts") or {}).get("supplementalDescription") or ""
    title = (it.get("fullTitle") or it.get("title") or "").rstrip("*").strip()
    if "pick&mix" in desc.lower() or "verschillende soorten" in desc.lower():
        return None  # a mix of unnamed wines can't be matched to one bottle
    price = (it.get("price") or {}).get("price")
    deal = (it.get("price") or {}).get("discount") or {}
    rec: dict = {"store": "lidl", "sku": str(it["productId"]), "title": title,
                 "is_alcohol_free": is_alcohol_free(f"{title} {desc}"), "in_stock": True}
    if (per_bottle := re.search(_EUR + r"\s*per fles(?!\s*bij aankoop)", desc)):
        rec["price_eur"] = _f(per_bottle[1])
    if (n_for := re.search(r"(?:" + _EUR + r"\s*-\s*)?" + _EUR + r"\s*voor\s*(\d+)\s*fles(?:sen)?", desc)):
        n = int(n_for[3])
        rec["promo_type"] = "multibuy"
        rec["promo_min_qty"] = n
        rec["effective_unit_price_eur"] = _per(_f(n_for[2]), n)
        if n_for[1] and "price_eur" not in rec:
            rec["price_eur"] = _per(_f(n_for[1]), n)
        rec["promo_label"] = deal.get("discountText") or n_for[0].split("-")[-1].strip()
    elif price:
        rec["price_eur"] = float(price)
        if deal.get("deletedPrice") and deal["deletedPrice"] > price:
            rec["regular_price_eur"] = float(deal["deletedPrice"])
            rec["promo_type"] = "amount"
            rec["promo_label"] = deal.get("discountText") or f"-{deal.get('percentageDiscount')}%"
    if not rec.get("price_eur"):
        return None
    rec.setdefault("regular_price_eur", rec["price_eur"])
    if (m := re.search(r"\b(19[5-9]\d|20\d\d)\b", desc)):
        rec["vintage"] = int(m[1])
    for pat, wt in _TYPES:
        if re.search(pat, leaf, re.I):
            rec["wine_type"] = wt
            break
    base = ((it.get("price") or {}).get("basePrice") or {}).get("text") or ""
    if (ml := parse_volume_ml(base.split(" - ")[0])) and "promo_min_qty" in rec and ml > 1000:
        ml //= rec["promo_min_qty"]  # base text describes the whole bundle
    if ml or (ml := parse_volume_ml(desc)):
        rec["volume_ml"] = ml
    if url := it.get("canonicalUrl"):
        rec["product_url"] = urllib.parse.urljoin("https://www.lidl.be", url)
    if img := it.get("image"):
        rec["image_url"] = img
    if "promo_type" in rec:
        if start := _day(it.get("storeStartDate")):
            rec["promo_start"] = start
        if end := _day(it.get("storeEndDate")):
            rec["promo_end"] = end
    return rec


def parse_grid(page: str) -> list[dict]:
    items = [json.loads(html.unescape(v)) for v in re.findall(r'data-grid-data="([^"]+)"', page)]
    return [r for r in map(to_listing, items) if r]


def collect() -> list[dict]:
    out: dict[str, dict] = {}
    for q in TERMS:
        for off in range(0, 480, 48):
            try:
                page = get(SEARCH + urllib.parse.urlencode({"q": q, "offset": off}))
            except urllib.error.HTTPError as e:
                if e.code == 404:  # no results
                    break
                raise
            n_items = page.count('data-grid-data="')
            new = 0
            for rec in parse_grid(page):
                if rec["sku"] not in out:
                    out[rec["sku"]] = rec
                    new += 1
            if n_items < 48 or not new:  # search is fuzzy: later pages are not wine
                break
            time.sleep(1)
    return list(out.values())
