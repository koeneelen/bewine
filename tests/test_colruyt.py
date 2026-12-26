"""Colruyt: real product/promotion records from the 2026-12-25 seed scrape (placeId 901)."""

import json
import urllib.error
from pathlib import Path

import pytest

from bewine.schema import validate_listing
from bewine.stores.be import colruyt

FIX = Path(__file__).parent / "fixtures" / "colruyt"
SEARCH = json.loads((FIX / "search.json").read_text(encoding="utf-8"))
PROMOS = {p["promotionId"]: p for p in json.loads((FIX / "promotions.json").read_text(encoding="utf-8"))["promotions"]}
TODAY = "2026-12-26"


def _recs():
    return {r["sku"]: r for r in (colruyt.to_listing(p, PROMOS, today=TODAY) for p in SEARCH["products"])}


def test_basic_fields():
    r = _recs()["1008277"]
    assert r["title"] == "CAVES ST-PIERRE Côtes du Rhône 75cl" and r["brand"] == "CAVES ST-PIERRE"
    assert r["price_eur"] == 5.55 and r["volume_ml"] == 750 and r["wine_type"] == "red" and r["in_stock"] is True
    assert r["branch_id"] == "901" and r["branch_name"] == "Colruyt (placeId 901)"
    assert r["image_url"].startswith("https://static.colruytgroup.com/")


def test_standing_volume_price_not_counted():
    r = _recs()["1008277"]  # "vanaf 6 st" 5.33: Colruyt's everyday quantity price
    assert r["promo_type"] == "volume_price" and r["promo_min_qty"] == 6 and r["effective_unit_price_eur"] == 5.33
    assert r["promo_counted"] is False


def test_second_half_price():
    r = _recs()["17879"]
    assert r["wine_type"] == "sparkling" and r["promo_type"] == "multibuy" and r["promo_label"] == "2e aan halve prijs"
    assert r["promo_min_qty"] == 2 and r["effective_unit_price_eur"] == 6.66
    assert r["promo_start"] == "2026-12-16" and r["promo_end"] == "2026-12-31"
    assert r["price_eur"] == 8.88 and "promo_counted" not in r


def test_three_for_two():
    r = _recs()["2954520"]
    assert r["promo_label"] == "3 voor 2" and r["promo_min_qty"] == 3 and r["effective_unit_price_eur"] == 3.97
    assert r["wine_type"] == "white"


def test_best_tier_wins():
    r = _recs()["1458767"]  # -20% from 3, -25% from 6
    assert r["promo_label"] == "-25% vanaf 6 st" and r["promo_min_qty"] == 6 and r["effective_unit_price_eur"] == 5.99


def test_bag_in_box_and_alcohol_free():
    recs = _recs()
    assert recs["1155924"]["volume_ml"] == 3000 and recs["1155924"]["wine_type"] == "white"
    assert recs["3745065"]["is_alcohol_free"] is True


def test_records_valid():
    for r in _recs().values():
        assert validate_listing(r) == [], r


def test_collect_pages_and_fetches_promotions(monkeypatch):
    calls = []

    def fake_get_json(url, headers=None, **kw):
        calls.append(url)
        assert headers["x-cg-apikey"] and "Origin" not in headers and "Referer" not in headers
        if "promotionIds=" in url:
            return {"promotions": list(PROMOS.values())}
        skip = int(url.split("skip=")[1].split("&")[0])
        page = SEARCH["products"][skip:skip + colruyt.PAGE_SIZE]
        return {"productsFound": len(SEARCH["products"]), "products": page}

    monkeypatch.setattr(colruyt, "get_json", fake_get_json)
    monkeypatch.setattr(colruyt, "PAGE_SIZE", 4)
    monkeypatch.setattr(colruyt, "_SLEEP", 0)
    recs = colruyt.collect()
    assert len(recs) == 6 and sum("product-search" in u for u in calls) == 2
    assert {r["sku"]: r for r in recs}["17879"]["promo_label"] == "2e aan halve prijs"


def test_antibot_answer_stops_the_run(monkeypatch):
    calls = []

    def blocked(url, headers=None, **kw):
        calls.append(url)
        raise urllib.error.HTTPError(url, 456, "AntiBot", {}, None)

    monkeypatch.setattr(colruyt, "get_json", blocked)
    with pytest.raises(urllib.error.HTTPError):
        colruyt.collect()
    assert len(calls) == 1  # no retrying through the block; yesterday's data stays (shrink guard)
