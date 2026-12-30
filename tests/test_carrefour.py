import urllib.error
from pathlib import Path

import pytest

from bewine.schema import validate_listing
from bewine.stores.be import carrefour

FIX = Path(__file__).parent / "fixtures" / "carrefour"


def _parse(name: str, wine_type: str | None = "red"):
    return carrefour.parse_tiles((FIX / name).read_text(encoding="utf-8"), wine_type)


def test_carrefour_parse_fixture():
    recs = {r["sku"]: r for r in _parse("rode-wijn-sample.html")}
    assert set(recs) == {"05794925", "05668451", "05584384", "07112201", "06461976"}
    # the first tile: a promo-percent wine with full metadata
    vintense = recs["05794925"]
    assert vintense["title"] == "Vintense Cabernet Sauvignon Alcohol Vrij 75cl"
    assert vintense["price_eur"] == 6.19
    assert vintense["volume_ml"] == 750 and vintense["wine_type"] == "red"
    assert vintense["promo_type"] == "multibuy" and vintense["promo_label"] == "2de aan -50%"
    assert vintense["promo_min_qty"] == 2 and vintense["effective_unit_price_eur"] == 4.64
    assert vintense["promo_end"] == "2027-01-05"
    assert vintense["product_url"] == "https://www.carrefour.be/nl/vintense-cabernet-sauvignon-alcohol-vrij-75cl/05794925.html"
    assert vintense["image_url"].startswith("https://cdn.carrefour.eu/")
    assert vintense["in_stock"] is True and vintense["is_alcohol_free"] is True  # "Alcohol Vrij"


def test_carrefour_alcohol_free_flagged():
    recs = {r["sku"]: r for r in _parse("rode-wijn-sample.html")}
    # "Alcohol Free 0.0%" is detected as alcohol-free
    assert recs["05668451"]["is_alcohol_free"] is True
    assert recs["05668451"]["title"] == "Merlot Alcohol Free 0.0% 75 cl"


def test_carrefour_multibuy_promo():
    recs = {r["sku"]: r for r in _parse("rode-wijn-sample.html")}
    # "2 + 1 gratis" is a multibuy deal
    r = recs["05584384"]
    assert r["promo_type"] == "multibuy" and r["promo_label"] == "2 + 1 gratis"
    assert r["price_eur"] == 6.99 and r["volume_ml"] == 750
    assert r["promo_min_qty"] == 3 and r["effective_unit_price_eur"] == 4.66


def test_carrefour_country_brand_dropped():
    recs = {r["sku"]: r for r in _parse("rode-wijn-sample.html")}
    # Carrefour's item_brand is often the country of origin, not the producer: leave brand empty then
    assert "brand" not in recs["06461976"] and "brand" not in recs["05794925"]


def test_carrefour_mixed_page_has_no_wine_type():
    # the mixed parent page (wine_type=None) leaves wine_type off the record
    recs = _parse("rode-wijn-sample.html", wine_type=None)
    assert recs and all("wine_type" not in r for r in recs)


def test_carrefour_empty_page():
    assert _parse("empty.html") == []


def test_carrefour_records_valid():
    for r in _parse("rode-wijn-sample.html"):
        assert validate_listing(r) == [], r

def test_carrefour_case_discount_not_counted():
    tile = _tile("1", "Some Wine 75cl", 9.99, promo="-10% voor 24")
    (r,) = carrefour.parse_tiles(tile, "red")
    assert r["promo_counted"] is False and r["promo_min_qty"] == 24


def _tile(pid, name, price, promo=None):
    import html, json
    obj = html.escape(json.dumps({"ecommerce": {"items": [{"item_id": pid, "item_name": name, "price": price,
                                                           "stock_status": "available"}]}}))
    p = f'<span class="promo-tag-text">{promo}</span>' if promo else ""
    return f'<div class="product js-product" data-pid="{pid}"><div data-select-item-event-object="{obj}"></div>{p}</div>'


def test_carrefour_collect_reads_sparkling_and_all_pages(monkeypatch):
    full = lambda ids: "".join(_tile(i, f"Wine {i} 75cl", 5.0) for i in ids)
    pages = {
        "nl/dranken/wijnen/rode-wijn?p=1": full([f"10{i:02d}" for i in range(36)]),
        "nl/dranken/wijnen/rode-wijn?p=2": full(["401"]),
        "nl/dranken/schuimwijnen-en-champagnes?p=1": full(["301"]),
    }
    monkeypatch.setattr(carrefour, "get", lambda url, **k: pages.get(url.removeprefix(carrefour.BASE), "<html></html>"))
    monkeypatch.setattr(carrefour, "_SLEEP", 0)
    recs = {r["sku"]: r for r in carrefour.collect()}
    assert recs["301"]["wine_type"] == "sparkling" and recs["401"]["wine_type"] == "red"
    assert len(recs) == 38


def _blocked_times(monkeypatch, n):
    calls = []

    def fake_get(url, **k):
        calls.append(url)
        if len(calls) <= n:
            raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
        return _tile("1", "Wine 75cl", 5.0)
    monkeypatch.setattr(carrefour, "get", fake_get)
    monkeypatch.setattr(carrefour, "_SLEEP", 0)
    monkeypatch.setattr(carrefour, "_BLOCK_WAITS", (0, 0))
    return calls


def test_carrefour_waits_out_a_short_block(monkeypatch):
    calls = _blocked_times(monkeypatch, 2)
    assert [r["sku"] for r in carrefour.collect()] == ["1"]
    assert calls[0] == calls[1] == calls[2]


def test_carrefour_gives_up_on_a_lasting_block(monkeypatch):
    calls = _blocked_times(monkeypatch, 99)
    with pytest.raises(urllib.error.HTTPError):
        carrefour.collect()
    assert len(calls) == 3
