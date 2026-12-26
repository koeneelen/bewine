"""Colruyt Belgium: the webshop's own product-search API on apip.colruyt.be.

Plain HTTP with the honest bewine User-Agent and the public `x-cg-apikey` the website hands every
visitor's browser (verified 2026-12-26: 200 without any browser disguise). Prices are per shop:
`placeId` (default 901, override with BEWINE_COLRUYT_PLACE_ID). Wine is category 421.

Each product carries the shelf price (`basicPrice`), Colruyt's everyday quantity price
("vanaf 6 st", `quantityPrice`) and the ids of any running promotions; the promotion details
(tiers like -25% from 2, "3 voor 2", "2e aan halve prijs") come from the promotion service.

Colruyt answers bursts with "456 AntiBot". The collector paces itself and never retries through
that answer: the run fails for Colruyt and the shrink guard keeps the previous day's data.
"""

from __future__ import annotations

import os
import re
import time
import urllib.parse
from decimal import Decimal

from bewine.delta import brussels_today
from bewine.stores.be.common import _money, get_json, is_alcohol_free, parse_volume_ml

GATEWAY = "https://apip.colruyt.be/gateway/"
SEARCH = GATEWAY + "emec.colruyt.protected.bffsvc/cg/nl/api/product-search-prs"
PROMOTIONS = GATEWAY + "ictmgmt.emarkecom.promotionretrsvc.v2/v2/nl/promotion"
API_KEY = os.environ.get("BEWINE_COLRUYT_API_KEY", "a8ylmv13-b285-4788-9e14-0f79b7ed2411")  # the website's public key
PLACE_ID = os.environ.get("BEWINE_COLRUYT_PLACE_ID", "901")
WINE_CATEGORY = "421"
PAGE_SIZE = 22        # what the website requests
_SLEEP = 3.0          # pause between requests: Colruyt blocks bursts
_MAX_PAGES = 60

_DNA = {"1": "white", "2": "red", "3": "rose", "4": "sparkling"}
_WORDS = [(r"\bros[ée]\b", "rose"), (r"champagne|cava|cr[ée]mant|prosecco|spumante|mousseux|schuimwijn|brut\b", "sparkling"),
          (r"\brood\b|\brouge\b|\btinto\b", "red"), (r"\bwit\b|\bblanc\b|\bblanco\b", "white")]


def _headers() -> dict[str, str]:
    return {"x-cg-apikey": API_KEY}


def _wine_type(p: dict) -> str:
    if wt := _DNA.get(str(p.get("wineDnaType") or "")):
        return wt
    name = (p.get("LongName") or "").lower()
    return next((wt for pat, wt in _WORDS if re.search(pat, name)), "other")


def _best_promo(base: Decimal, p: dict, promos: dict[str, dict]) -> dict:
    """The deal with the lowest price per bottle among the product's running promotions."""
    best: dict = {}
    for ref in p.get("promotion") or []:
        promo = promos.get(ref.get("techPromoId") or "")
        for tier in (promo or {}).get("benefit") or []:
            pct, qty = Decimal(str(tier.get("benefitPercentage") or 0)), int(tier.get("minLimit") or 1)
            if pct <= 0:
                continue
            eff = _money(base * (100 - pct) / 100)
            if best and eff >= best["effective_unit_price_eur"]:
                continue
            if promo.get("secondItemHalfPrice"):
                label, kind = "2e aan halve prijs", "multibuy"
            elif qty == 3 and abs(pct - Decimal("33.34")) < Decimal("0.1"):
                label, kind = "3 voor 2", "multibuy"
            elif qty == 2 and pct >= Decimal("49.9"):
                label, kind = "1+1 gratis", "multibuy"
            else:
                label, kind = (f"-{pct.normalize():f}% vanaf {qty} st" if qty > 1 else f"-{pct.normalize():f}%"), "percent"
            best = {"promo_type": kind, "promo_label": label, "effective_unit_price_eur": eff}
            if qty > 1:
                best["promo_min_qty"] = qty
            if promo.get("activeStartDate"):
                best["promo_start"] = promo["activeStartDate"]
            if promo.get("activeEndDate"):
                best["promo_end"] = promo["activeEndDate"]
    return best


def to_listing(p: dict, promos: dict[str, dict], *, today: str | None = None) -> dict | None:
    """One product-search record -> one listing record, or None if it has no price."""
    title = (p.get("LongName") or p.get("name") or "").strip()
    price = (p.get("price") or {}).get("basicPrice")
    if not title or not isinstance(price, (int, float)) or price <= 0 or not p.get("technicalArticleNumber"):
        return None
    pr = p["price"]
    rec: dict = {"store": "colruyt", "sku": str(p["technicalArticleNumber"]), "title": title,
                 "wine_type": _wine_type(p), "price_eur": float(price), "in_stock": bool(p.get("isAvailable", True)),
                 "is_alcohol_free": bool(p.get("isAlcoholFree")) or is_alcohol_free(title),
                 "branch_id": PLACE_ID, "branch_name": f"Colruyt (placeId {PLACE_ID})"}
    if brand := (p.get("brand") or "").strip():
        rec["brand"] = brand
    if ml := parse_volume_ml(p.get("content") or "") or parse_volume_ml(title):
        rec["volume_ml"] = ml
    if img := p.get("fullImage") or p.get("thumbNail"):
        rec["image_url"] = img
    base = Decimal(str(price))
    if promo := _best_promo(base, p, promos):
        if promo["promo_type"] == "percent" and "promo_min_qty" not in promo and (promo.get("promo_start") or "") <= (today or brussels_today()):
            rec["regular_price_eur"], rec["price_eur"] = rec["price_eur"], promo.pop("effective_unit_price_eur")
        rec.update(promo)
    elif (qp := pr.get("quantityPrice")) and qp < price:
        # "vanaf 6 st": Colruyt's everyday quantity price, not this week's offer
        rec.update(promo_type="volume_price", promo_label=f"vanaf {float(pr.get('quantityPriceQuantity') or 0):.0f} st (vaste volumeprijs)",
                   promo_min_qty=int(float(pr.get("quantityPriceQuantity") or 0)) or None,
                   effective_unit_price_eur=float(qp), promo_counted=False)
    return {k: v for k, v in rec.items() if v is not None}


def _search(skip: int) -> dict:
    q = {"placeId": PLACE_ID, "size": PAGE_SIZE, "skip": skip, "sort": "relevancy asc", "isAvailable": "true",
         "wineMatchRequired": "false", "categoryIds": WINE_CATEGORY}
    return get_json(f"{SEARCH}?{urllib.parse.urlencode(q)}", headers=_headers())


def _promotions(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 20):
        q = {"promotionIds": ",".join(ids[i:i + 20]), "clientCode": "CLP", "placeId": PLACE_ID}
        data = get_json(f"{PROMOTIONS}?{urllib.parse.urlencode(q)}", headers=_headers())
        out.update({p["promotionId"]: p for p in data.get("promotions") or [] if p.get("promotionId")})
        time.sleep(_SLEEP)
    return out


def collect() -> list[dict]:
    """Colruyt's wine range for one shop (placeId), with promotion tiers applied."""
    products: list[dict] = []
    for page in range(_MAX_PAGES):
        data = _search(page * PAGE_SIZE)
        batch = data.get("products") or []
        products += batch
        if not batch or len(products) >= int(data.get("productsFound") or 0):
            break
        time.sleep(_SLEEP)
    ids = sorted({ref["techPromoId"] for p in products for ref in p.get("promotion") or [] if ref.get("techPromoId")})
    promos = _promotions(ids) if ids else {}
    today = brussels_today()
    out: dict[str, dict] = {}
    for p in products:
        if (rec := to_listing(p, promos, today=today)) and rec["sku"] not in out:
            out[rec["sku"]] = rec
    return list(out.values())
