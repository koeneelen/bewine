"""AH Belgium: product dicts shaped like real api.ah.be search results (2026-12-26)."""

from bewine.schema import validate_listing
from bewine.stores.be import ah

TODAY = "2026-12-26"


def _p(**kw):
    base = {"webshopId": 1, "title": "Wine", "salesUnitSize": "0,75 l", "priceBeforeBonus": 6.49,
            "orderAvailabilityStatus": "IN_ASSORTMENT", "discountLabels": []}
    return base | kw


def _lab(code, desc, **kw):
    return [{"code": code, "defaultDescription": desc} | kw]


def test_six_bottle_box_volume():
    r = ah.to_listing(_p(title="19 Crimes Red Blend 6 flessen", salesUnitSize="6 stuks", priceBeforeBonus=59.94),
                      "red", today=TODAY)
    assert r["volume_ml"] == 4500


def test_plain_box_is_not_a_promo():
    r = ah.to_listing(_p(title="19 Crimes Red Blend 6 flessen", salesUnitSize="6 stuks", priceBeforeBonus=59.94,
                         discountLabels=_lab("DISCOUNT_BUNDLE", "pakket")), "red", today=TODAY)
    assert "promo_type" not in r and r["price_eur"] == 59.94


def test_box_discount_is_a_price_cut():
    r = ah.to_listing(_p(title="Undurraga Cabernet sauvignon 6 flessen", salesUnitSize="6 stuks", currentPrice=16.77,
                         priceBeforeBonus=33.54, bonusStartDate=TODAY, bonusEndDate="2026-12-27",
                         discountLabels=_lab("DISCOUNT_BUNDLE", "pakketkorting")), "red", today=TODAY)
    assert r["price_eur"] == 16.77 and r["regular_price_eur"] == 33.54 and r["promo_type"] == "amount"
    assert not r.get("promo_min_qty")


def test_standing_volume_discount_not_counted():
    r = ah.to_listing(_p(title="Hardys Cabernet shiraz merlot 6 flessen", salesUnitSize="6 stuks", currentPrice=48.55,
                         priceBeforeBonus=53.94, bonusStartDate=TODAY,
                         discountLabels=_lab("DISCOUNT_BUNDLE_BULK", "10% volume voordeel", percentage=10)), "red", today=TODAY)
    assert r["price_eur"] == 48.55 and "regular_price_eur" not in r and r["promo_counted"] is False


def test_future_promo_keeps_todays_price():
    r = ah.to_listing(_p(title="Fantini Puglia primitivo", currentPrice=3.99, priceBeforeBonus=6.49,
                         bonusStartDate="2026-12-28", bonusEndDate="2027-01-03",
                         discountLabels=_lab("DISCOUNT_FIXED_PRICE", "voor 3.99", price=3.99)), "red", today=TODAY)
    assert r["price_eur"] == 6.49 and "regular_price_eur" not in r
    assert r["effective_unit_price_eur"] == 3.99 and r["promo_start"] == "2026-12-28"


def test_current_one_plus_one():
    r = ah.to_listing(_p(title="Undurraga Merlot", priceBeforeBonus=5.59, bonusStartDate="2026-12-21", bonusEndDate="2026-12-27",
                         discountLabels=_lab("DISCOUNT_X_PLUS_Y_FREE", "1+1 gratis", count=1, freeCount=1)), "red", today=TODAY)
    assert r["price_eur"] == 5.59 and r["promo_min_qty"] == 2 and r["effective_unit_price_eur"] == 2.8


def test_records_valid():
    for p in (_p(), _p(title="X 6 flessen", salesUnitSize="6 stuks", discountLabels=_lab("DISCOUNT_BUNDLE", "pakket"))):
        assert validate_listing(ah.to_listing(p, "red", today=TODAY)) == []
