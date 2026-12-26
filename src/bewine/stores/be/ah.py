"""Albert Heijn Belgium: the webshop's own search API (`api.ah.be`, the same one the
AH app uses). No key, no login — an anonymous token plus the `X-Application` header is
all it takes, and the wine taxonomy is filterable by node id, so the whole wine
assortment is a handful of paged queries instead of fuzzy search scraping.

Wine taxonomy roots (taxonomyId) on api.ah.be — verified by sweeping node ids 21000-25000:
  21532  Rode wijn (red, ~178)     21613  Witte wijn (white, ~116)
  21539  Rosé (~64)                23522  Bubbels en mousserende wijn (sparkling, ~86)
Roots include their sub-nodes (Cava, Prosecco, Champagne, grape varieties, ...).
A node's product count is its own; the four roots do not overlap.

Promos come from `discountLabels` on each product (DISCOUNT_PERCENTAGE, DISCOUNT_FIXED_PRICE,
DISCOUNT_X_PLUS_Y_FREE, DISCOUNT_ONE_FREE, DISCOUNT_BUNDLE_BULK) plus the bonus dates/mechanism
fields. Prices are national webshop prices; stock is assumed for anything `IN_ASSORTMENT`
(no store context without a login), and the result is treated as `auto`-collected.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request

from bewine.delta import brussels_today
from bewine.stores.be.common import USER_AGENT, effective_price, get_json, is_alcohol_free, multibuy_deal, parse_volume_ml

API = "https://api.ah.be"
AUTH_URL = f"{API}/mobile-auth/v1/auth/token/anonymous"
SEARCH_URL = f"{API}/mobile-services/product/search/v2"
APP_ID = "AHBEWEBSHOP"
CLIENT_ID = "appie"

# the four wine roots; counts are their own subtree, no overlap between them
WINE_TAXA = {
    "red": 21532,
    "white": 21613,
    "rose": 21539,
    "sparkling": 23522,
}
PAGE_SIZE = 100  # API caps at 100; 4 roots * ~2 pages each
_SLEEP = 0.5     # polite pause between pages

_DESC_TAG = re.compile(r"<[^>]+>")
_DESC_SEP = re.compile(r"\|\||\|")
def _token() -> str:
    """Anonymous webshop token (the app's own auth endpoint; no account needed)."""
    req = urllib.request.Request(AUTH_URL, data=json.dumps({"clientId": CLIENT_ID}).encode(),
                                 headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["access_token"]


def _search(token: str, taxonomy_id: int, page: int) -> dict:
    url = f"{SEARCH_URL}?{urllib.parse.urlencode({'taxonomyId': taxonomy_id, 'page': page, 'pageSize': PAGE_SIZE})}"
    return get_json(url, headers={"Authorization": f"Bearer {token}", "X-Application": APP_ID})


def _highlights(p: dict) -> str:
    """The spec-sheet part of the product description, stripped to plain text.

    `descriptionHighlights` is HTML with a `<ul>` of `**label:** value||` pairs — the wine's
    colour/taste, grapes, country/region, food pairing and awards live there.
    """
    html = p.get("descriptionHighlights") or ""
    if not html:
        return ""
    text = _DESC_TAG.sub(" ", html)
    text = text.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">")
    parts = [seg.strip() for seg in _DESC_SEP.split(text) if seg.strip()]
    return " | ".join(parts)


def _vintage(p: dict, hl: str) -> int | None:
    m = re.search(r"\b(19[5-9]\d|20\d\d)\b", f"{p.get('title', '')} {hl}")
    return int(m[1]) if m else None


def _grape(hl: str) -> str | None:
    m = re.search(r"Druivenras:\s*([^|]+)", hl, re.I)
    return m[1].strip() if m else None


def _country_region(hl: str) -> tuple[str | None, str | None]:
    m = re.search(r"Land, streek:\s*([^|]+)", hl, re.I)
    if not m:
        return None, None
    bits = [b.strip() for b in m[1].split(",") if b.strip()]
    if not bits:
        return None, None
    return (bits[0], ", ".join(bits[1:])) if len(bits) >= 2 else (bits[0], None)


def _promo(p: dict) -> dict:
    """Map one product's discountLabels/bonus fields to the listing promo schema.

    Prices are set in to_listing; this only describes the deal.
    """
    labels = p.get("discountLabels") or []
    if not labels:
        return {}
    label = labels[0]
    code = label.get("code")
    desc = label.get("defaultDescription") or p.get("bonusMechanism")
    cut = (p.get("currentPrice") or 0) and (p.get("priceBeforeBonus") or 0) > p["currentPrice"]
    out: dict = {"promo_label": desc}
    if code in ("DISCOUNT_X_PLUS_Y_FREE", "DISCOUNT_ONE_FREE") or multibuy_deal(desc):
        out["promo_type"] = "multibuy"
        deal = multibuy_deal(desc)
        out["promo_min_qty"] = deal[0] if deal else (label.get("count") or 0) + (label.get("freeCount") or 0) or 2
    elif code == "DISCOUNT_BUNDLE_BULK":
        # "10% volume voordeel" on 6-bottle boxes: a standing box price, not a weekly offer
        out.update(promo_type="volume_price", promo_counted=False)
    elif code == "DISCOUNT_PERCENTAGE" and cut:
        out["promo_type"] = "percent"
    elif code == "DISCOUNT_FIXED_PRICE" and cut:
        out["promo_type"] = "price"
    elif code == "DISCOUNT_BUNDLE" and cut:  # "pakketkorting": the box itself is cheaper
        out["promo_type"] = "amount"
    else:  # e.g. plain "pakket" (just a box of six), or a label without a price cut
        return {}
    if p.get("bonusStartDate"):
        out["promo_start"] = p["bonusStartDate"]
    if p.get("bonusEndDate") and not str(p["bonusEndDate"]).startswith("2999"):
        out["promo_end"] = p["bonusEndDate"]
    return out


_BOX = re.compile(r"\b(\d+)\s*flessen\b", re.I)


def to_listing(p: dict, wine_type: str, *, today: str | None = None) -> dict | None:
    """One search-API product -> one listing record, or None if it isn't a single bottle we can price."""
    title = (p.get("title") or "").strip()
    if not title:
        return None
    # only sellable items; skip out-of-assortment and non-orderable
    if p.get("orderAvailabilityStatus") not in (None, "IN_ASSORTMENT") or p.get("isOrderable") is False:
        return None
    shelf = p.get("priceBeforeBonus") or p.get("currentPrice")
    if not shelf or shelf <= 0:
        return None
    promo = _promo(p)
    future = (promo.get("promo_start") or "") > (today or brussels_today())
    rec: dict = {"store": "ah", "sku": str(p["webshopId"]), "title": title, "wine_type": wine_type,
                 "price_eur": float(shelf), "in_stock": True, "is_alcohol_free": is_alcohol_free(title)}
    cur = p.get("currentPrice")
    if cur and cur < shelf:
        if future:  # the API already shows next week's price; today you still pay the shelf price
            rec["effective_unit_price_eur"] = float(cur)
        elif promo.get("promo_counted") is False:  # standing box price: that's simply the price
            rec["price_eur"] = float(cur)
        else:
            rec["price_eur"], rec["regular_price_eur"] = float(cur), float(shelf)
    if p.get("brand"):
        rec["brand"] = p["brand"]
    if p.get("salesUnitSize"):
        rec["size"] = p["salesUnitSize"]
    ml = parse_volume_ml(p.get("salesUnitSize") or "") or parse_volume_ml(title)
    if (box := _BOX.search(title)) and (ml or 750) <= 750:  # "6 flessen" sold as "6 stuks": six 75 cl bottles
        ml = int(box[1]) * (ml or 750)
    if ml:
        rec["volume_ml"] = ml
    rec.update(promo)
    if promo.get("promo_type") == "multibuy":
        rec["effective_unit_price_eur"] = effective_price(rec["price_eur"], "multibuy", promo.get("promo_min_qty"),
                                                          promo.get("promo_label"))
    rec = {k: v for k, v in rec.items() if v is not None}
    hl = _highlights(p)
    if (v := _vintage(p, hl)):
        rec["vintage"] = v
    if (g := _grape(hl)):
        rec["grape"] = g
    country, region = _country_region(hl)
    if country:
        rec["country"] = country
    if region:
        rec["region"] = region
    if imgs := p.get("images"):
        # images come largest-first; take the biggest rendition
        rec["image_url"] = max(imgs, key=lambda i: i.get("width") or 0).get("url")
    rec["product_url"] = f"https://www.ah.be/beste-online-boodschappen/nl/{p['webshopId']}.html"
    return rec


def collect() -> list[dict]:
    """The whole Belgian AH wine assortment across the four taxonomy roots."""
    token = _token()
    out: dict[str, dict] = {}
    for wine_type, tax_id in WINE_TAXA.items():
        page = 0
        while True:
            data = _search(token, tax_id, page)
            products = data.get("products") or []
            total_pages = ((data.get("page") or {}).get("totalPages") or 1)
            for prod in products:
                if (rec := to_listing(prod, wine_type)) and rec["sku"] not in out:
                    out[rec["sku"]] = rec
            page += 1
            if page >= total_pages or not products:
                break
            time.sleep(_SLEEP)
    return list(out.values())