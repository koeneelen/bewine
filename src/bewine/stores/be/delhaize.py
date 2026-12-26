"""Delhaize Belgium: the webshop's own GraphQL API (`www.delhaize.be/api/v1/`).

One named `ProductSearch` query on the wine root category `v2WIN` ("Wijn & bubbels") pages the
whole assortment (it's recursive: ~1250 products in ~26 pages of 50). `lang: "nl"` gives Dutch
names, countries and links. The API's `name` leaves out the producer, which is in
`manufacturerName`; the title is "<producer> <name>", the same as the webshop and the seed data.
The colour comes from the category codes (`v2WINRED...`, also for bag-in-box `v2WINREDBIB`), else the
link or title. The bottle size is `price.supplementaryPriceLabel2` ("75 cl", "3 l").

`price.value` is the shelf price; a promo is described in `potentialPromotions` (seen 2026-12-26:
"-25%", "2+1 gratis", "2de tegen -50%", "- €4", "- €2.5 voor 2"), with UTC start/end times.

The edge rate-limits bursts (a few dozen quick requests -> site-wide 403 for ~2 minutes), so the
collector paces itself and waits once on a 403/429. robots.txt doesn't disallow /api/.
"""

from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from bewine.delta import brussels_today
from bewine.stores.be.common import USER_AGENT, _money, is_alcohol_free, multibuy_deal, parse_volume_ml

API = "https://www.delhaize.be/api/v1/"
BASE = "https://www.delhaize.be"
ROOT_CATEGORY = "v2WIN"
PAGE_SIZE = 50        # max the API accepts
_SLEEP = 2.0          # pause between pages (the edge rate-limits bursts)
_BACKOFF = 120.0      # a 403 block clears after ~2 minutes of quiet
_MAX_PAGES = 60       # safety cap: 3000 products

_QUERY = """query ProductSearch($category: String, $pageNumber: Int, $pageSize: Int) {
  productSearch(searchQuery: "", category: $category, pageNumber: $pageNumber, pageSize: $pageSize, lang: "nl") {
    products {
      code
      name
      manufacturerName
      description
      url
      country
      price { value supplementaryPriceLabel2 }
      categories { code }
      stock { inStock }
      images { url }
      potentialPromotions { description toDisplay startDate endDate }
    }
  }
}"""

_BRUSSELS = ZoneInfo("Europe/Brussels")
_CODES = {"v2WINRED": "red", "v2WINWHI": "white", "v2WINROS": "rose", "v2WINBUB": "sparkling"}
_WORDS = [(r"\bros[ée]", "rose"), (r"schuimwijn|bubbel|champagne|cava|prosecco|cr[ée]mant", "sparkling"),
          (r"\brode?\b|rode-wijn", "red"), (r"\bwit(te)?\b|witte-wijn", "white")]


def _post(variables: dict) -> dict:
    """One GraphQL POST; waits out one 403/429 rate-limit block, then retries once."""
    body = json.dumps({"query": _QUERY, "variables": variables, "operationName": "ProductSearch"}).encode()
    headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json",
               "X-Apollo-Operation-Name": "ProductSearch"}  # the API rejects operations without it
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(API, data=body, headers=headers), timeout=30) as resp:
                data = resp.read()
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            out = json.loads(data)
            if out.get("errors"):
                raise ValueError(f"GraphQL error: {out['errors']}")
            return out
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) and attempt == 0:
                time.sleep(_BACKOFF)
                continue
            raise
    raise AssertionError("unreachable")


def _day(stamp: str | None) -> str | None:
    """'11/11/2026 23:00:00' (UTC) -> '2026-11-12' (the Brussels day)."""
    try:
        utc = datetime.strptime(stamp or "", "%d/%m/%Y %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return utc.astimezone(_BRUSSELS).date().isoformat()


def _wine_type(p: dict, title: str) -> str:
    for c in p.get("categories") or []:
        if wt := _CODES.get((c.get("code") or "")[:8]):
            return wt
    text = f"{title} {p.get('url') or ''}".lower().replace("wijn-and-bubbels", "")  # root segment
    return next((wt for pat, wt in _WORDS if re.search(pat, text)), "other")


def _apply_promo(rec: dict, promos: list[dict] | None, today: str) -> None:
    """Add promo fields; today's price drops only for a running one-bottle promo."""
    promo = next((x for x in promos or [] if x.get("toDisplay")), None)
    label = ((promo or {}).get("description") or "").strip()
    if not label:
        return
    shelf = Decimal(str(rec["price_eur"]))
    fields: dict = {"promo_label": label}
    if deal := multibuy_deal(label):
        fields.update(promo_type="multibuy", promo_min_qty=deal[0], effective_unit_price_eur=_money(shelf * deal[1]))
    elif m := re.fullmatch(r"-\s*(\d+)\s*%", label):
        fields.update(promo_type="percent", effective_unit_price_eur=_money(shelf * (100 - int(m[1])) / 100))
    elif m := re.fullmatch(r"-\s*€\s*(\d+(?:[.,]\d+)?)(?:\s*voor\s*(\d+))?", label):
        off, qty = Decimal(m[1].replace(",", ".")), int(m[2] or 1)
        if off / qty >= shelf:
            return
        fields.update(promo_type="multibuy" if qty > 1 else "amount", effective_unit_price_eur=_money(shelf - off / qty))
        if qty > 1:
            fields["promo_min_qty"] = qty
    else:
        return  # a promo we can't price ("gratis glas", ...): leave it out rather than show a fake deal
    if start := _day(promo.get("startDate")):
        fields["promo_start"] = start
    if end := _day(promo.get("endDate")):
        fields["promo_end"] = end
    if fields["promo_type"] != "multibuy" and (fields.get("promo_start") or "") <= today:
        # running one-bottle promo: that's today's till price
        rec["regular_price_eur"] = rec["price_eur"]
        rec["price_eur"] = fields.pop("effective_unit_price_eur")
    rec.update(fields)


def to_listing(p: dict, *, today: str | None = None) -> dict | None:
    """One GraphQL product -> one listing record, or None if it can't be priced."""
    name = re.sub(r"\s*\|\s*", " ", (p.get("name") or "")).strip()
    price = (p.get("price") or {}).get("value")
    if not name or not isinstance(price, (int, float)) or price <= 0:
        return None
    maker = (p.get("manufacturerName") or "").strip()
    title = name if not maker or name.lower().startswith(maker.lower()) else f"{maker} {name}"
    url = p.get("url") or ""
    rec: dict = {
        "store": "delhaize",
        "sku": str(p["code"]),
        "title": title,
        "wine_type": _wine_type(p, title),
        "price_eur": float(price),
        "in_stock": bool((p.get("stock") or {}).get("inStock")),
        "is_alcohol_free": is_alcohol_free(title),
    }
    if maker:
        rec["brand"] = maker
    if url:
        rec["product_url"] = url if url.startswith("http") else f"{BASE}{url}"
    if (imgs := p.get("images")) and (first := imgs[0].get("url")):
        rec["image_url"] = first if first.startswith("http") else f"{BASE}{first}"
    if country := (p.get("country") or "").strip():
        rec["country"] = country
    size = (p.get("price") or {}).get("supplementaryPriceLabel2") or ""
    if ml := parse_volume_ml(size) or parse_volume_ml(title) or parse_volume_ml(p.get("description") or ""):
        rec["volume_ml"] = ml
    _apply_promo(rec, p.get("potentialPromotions"), today or brussels_today())
    return rec


def collect() -> list[dict]:
    """The whole Delhaize wine assortment, deduplicated by product code."""
    out: dict[str, dict] = {}
    today = brussels_today()
    for page in range(_MAX_PAGES):
        data = _post({"category": ROOT_CATEGORY, "pageNumber": page, "pageSize": PAGE_SIZE})
        products = ((data.get("data") or {}).get("productSearch") or {}).get("products") or []
        for prod in products:
            if (rec := to_listing(prod, today=today)) and rec["sku"] not in out:
                out[rec["sku"]] = rec
        if len(products) < PAGE_SIZE:  # a short page is the last one
            break
        time.sleep(_SLEEP)
    return list(out.values())
