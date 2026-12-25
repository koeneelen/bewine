from datetime import date
from pathlib import Path

from bewine.schema import validate_listing
from bewine.stores.be import aldi
from bewine.stores.be.common import pack_count, parse_volume_ml

FIX = Path(__file__).parent / "fixtures" / "aldi"


def _parse(name: str, wine_type: str | None = "red"):
    return aldi.parse_tiles((FIX / name).read_text(encoding="utf-8"), wine_type, today=date(2026, 12, 25))


def test_aldi_parse_fixture():
    recs = {r["sku"]: r for r in _parse("rode-wijn.html")}
    assert set(recs) == {"3001670", "4974", "0656", "4594"}
    cdp = recs["4974"]
    assert cdp["title"] == "Châteauneuf-du-Pape AOP 'Cellier des Princes'"
    assert (cdp["price_eur"], cdp["regular_price_eur"]) == (16.99, 17.99)
    assert (cdp["promo_start"], cdp["promo_end"]) == ("2026-12-21", "2026-12-27")
    assert cdp["promo_type"] == "amount" and cdp["volume_ml"] == 750 and cdp["wine_type"] == "red"
    assert cdp["product_url"].startswith("https://www.aldi.be/product/")
    plain = recs["0656"]
    assert plain["regular_price_eur"] == plain["price_eur"] == 7.99 and "promo_type" not in plain


def test_aldi_pack_of_two():
    r = {r["sku"]: r for r in _parse("rode-wijn.html")}["3001670"]
    assert (r["price_eur"], r["regular_price_eur"], r["volume_ml"]) == (23.98, 31.98, 1500)
    assert "effective_unit_price_eur" not in r  # price / volume_ml gives 11.99 per 75 cl
    assert r["promo_label"] == "2e aan -50%"


def test_aldi_sizes():
    assert parse_volume_ml("75 cl") == 750
    assert parse_volume_ml("37.5 cl") == 375
    assert parse_volume_ml("100 ml") == 100
    assert parse_volume_ml("bag-in-box 3 l") == 3000
    assert parse_volume_ml("2 x 75 cl") == 1500 and pack_count("2 x 75 cl") == 2
    assert parse_volume_ml("0,75 l") == 750
    assert parse_volume_ml("6 stuks") is None and pack_count("75 cl") == 1
    assert {r["sku"]: r for r in _parse("rode-wijn.html")}["4594"]["volume_ml"] == 3000


def test_aldi_promo_dates_roll_over_new_year():
    assert aldi.parse_dates("28.12 - 03.01", date(2026, 12, 25)) == ("2026-12-28", "2027-01-03")
    assert aldi.parse_dates("28.12 - 03.01", date(2027, 1, 2)) == ("2026-12-28", "2027-01-03")


def test_aldi_empty_page():
    assert _parse("empty.html") == []


def test_aldi_records_valid():
    for r in _parse("rode-wijn.html"):
        assert validate_listing(r) == [], r
