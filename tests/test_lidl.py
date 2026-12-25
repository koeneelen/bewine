from pathlib import Path

from bewine.schema import validate_listing
from bewine.stores.be import lidl

FIX = Path(__file__).parent / "fixtures" / "lidl" / "search-wijn.html"


def _recs():
    return {r["sku"]: r for r in lidl.parse_grid(FIX.read_text(encoding="utf-8"))}


def test_lidl_parse_fixture():
    # pick&mix "Wijn of bubbels", rum and the price-less Puglia are skipped
    assert set(_recs()) == {"10034352", "10034338", "10025162"}


def test_lidl_martini_two_for():
    r = _recs()["10034352"]
    assert r["effective_unit_price_eur"] == 5.0
    assert r["regular_price_eur"] == r["price_eur"] == 9.99
    assert r["promo_min_qty"] == 2 and r["promo_type"] == "multibuy"
    assert r["wine_type"] == "sparkling"


def test_lidl_pinot_grigio_five_plus_one():
    r = _recs()["10034338"]
    assert r["promo_min_qty"] == 6
    assert r["effective_unit_price_eur"] == 5.83
    assert r["price_eur"] == r["regular_price_eur"] == 6.99
    assert r["vintage"] == 2025 and r["wine_type"] == "white"
    assert r["promo_label"] == "ACTIE 5 + 1 GRATIS"
    assert r["product_url"] == "https://www.lidl.be/p/nl-BE/pinot-grigio-doc-delle-venezie-premium/p10034338"


def test_lidl_strike_price_wine():
    r = _recs()["10025162"]
    assert (r["price_eur"], r["regular_price_eur"], r["promo_type"]) == (14.49, 16.99, "amount")
    assert r["vintage"] == 2024 and r["volume_ml"] == 750 and "promo_end" not in r


def test_lidl_records_valid():
    for r in _recs().values():
        assert validate_listing(r) == [], r
