"""Unit tests for the Delhaize GraphQL collector. `to_listing` is pure, so no network needed."""

from bewine.schema import validate_listing
from bewine.stores.be import delhaize

TODAY = "2026-12-26"


# A product exactly as the productSearch GraphQL endpoint returns it (verified shape).
_SAMPLE = {
    "code": "S2022050300625540000",
    "name": "Rioja Crianza",
    "manufacturerName": "Beronia",
    "description": "A Spanish Tempranillo, 75 cl bottle.",
    "url": "/nl/shop/Wijn-and-bubbels/Rode-wijn/Spanje/Rioja-Crianza/p/S2022050300625540000",
    "country": "Spanje",
    "price": {"value": 8.99, "unit": "piece"},
    "stock": {"inStock": True},
    "images": [{"url": "/medias/sys_master/products/hb8/h6d/14002203164702.jpg"}],
    "categories": [{"code": "v2WINRED", "name": "Red wine"}],
}


def test_to_listing_full():
    rec = delhaize.to_listing(_SAMPLE, today=TODAY)
    assert rec is not None
    assert rec["store"] == "delhaize"
    assert rec["sku"] == "S2022050300625540000"
    assert rec["title"] == "Beronia Rioja Crianza" and rec["brand"] == "Beronia"  # same title as the seed
    assert rec["wine_type"] == "red"
    assert rec["price_eur"] == 8.99
    assert rec["in_stock"] is True
    assert rec["is_alcohol_free"] is False
    assert rec["country"] == "Spanje"
    assert rec["product_url"] == "https://www.delhaize.be/nl/shop/Wijn-and-bubbels/Rode-wijn/Spanje/Rioja-Crianza/p/S2022050300625540000"
    assert rec["image_url"] == "https://www.delhaize.be/medias/sys_master/products/hb8/h6d/14002203164702.jpg"
    # volume parsed out of the description ("75 cl")
    assert rec["volume_ml"] == 750
    assert validate_listing(rec) == []


def test_to_listing_skips_unpriceable():
    # no price -> None
    assert delhaize.to_listing({**_SAMPLE, "price": None}, today=TODAY) is None
    assert delhaize.to_listing({**_SAMPLE, "price": {"value": 0}}, today=TODAY) is None
    # no title -> None
    assert delhaize.to_listing({**_SAMPLE, "name": "  "}, today=TODAY) is None


def test_to_listing_relative_urls_absolutised():
    rec = delhaize.to_listing({**_SAMPLE, "url": "/p/X", "images": [{"url": "/i/Y.jpg"}]}, today=TODAY)
    assert rec["product_url"] == "https://www.delhaize.be/p/X"
    assert rec["image_url"] == "https://www.delhaize.be/i/Y.jpg"


def test_to_listing_already_absolute_urls_kept():
    rec = delhaize.to_listing({**_SAMPLE, "url": "https://example.test/p/X",
                               "images": [{"url": "https://example.test/i.jpg"}]}, today=TODAY)
    assert rec["product_url"] == "https://example.test/p/X"
    assert rec["image_url"] == "https://example.test/i.jpg"


def test_to_listing_missing_optional_fields():
    # country null, no images, no description -> still a valid minimal record
    rec = delhaize.to_listing({**_SAMPLE, "country": None, "images": [], "description": None}, today=TODAY)
    assert "country" not in rec
    assert "image_url" not in rec
    assert validate_listing(rec) == []


def test_query_is_named_and_parameterised():
    # the endpoint rejects anonymous queries and needs the operation name + variable types
    assert "query ProductSearch(" in delhaize._QUERY
    assert "$category: String" in delhaize._QUERY
    assert "$pageNumber: Int" in delhaize._QUERY
    assert "$pageSize: Int" in delhaize._QUERY
    assert 'lang: "nl"' in delhaize._QUERY and "manufacturerName" in delhaize._QUERY


def _promo(desc, start="11/11/2026 23:00:00", end="06/01/2027 22:59:00", **kw):
    return {**_SAMPLE, "price": {"value": kw.get("price", 8.99)},
            "potentialPromotions": [{"title": desc, "description": desc, "toDisplay": True, "startDate": start, "endDate": end}]}


def test_wine_type_from_url():
    for seg, wt in [("Rode-wijn", "red"), ("Witte-wijn", "white"), ("Rose-wijn", "rose"), ("Bubbels", "sparkling"),
                    ("Wijnen", "other")]:
        rec = delhaize.to_listing({**_SAMPLE, "categories": [], "url": f"/nl/shop/Wijn-and-bubbels/{seg}/X/p/1"},
                                  today=TODAY)
        assert rec["wine_type"] == wt, seg


def test_percent_promo_is_todays_price():
    rec = delhaize.to_listing(_promo("-25%"), today=TODAY)
    assert rec["price_eur"] == 6.74 and rec["regular_price_eur"] == 8.99 and rec["promo_type"] == "percent"
    assert rec["promo_start"] == "2026-11-12" and rec["promo_end"] == "2027-01-06"  # UTC -> Brussels days


def test_multibuy_promos():
    r = delhaize.to_listing(_promo("2+1 gratis", price=10.99), today=TODAY)
    assert r["price_eur"] == 10.99 and r["promo_min_qty"] == 3 and r["effective_unit_price_eur"] == 7.33
    r = delhaize.to_listing(_promo("2de tegen -50%"), today=TODAY)
    assert r["promo_min_qty"] == 2 and r["effective_unit_price_eur"] == 6.74
    r = delhaize.to_listing(_promo("- €2.5 voor 2"), today=TODAY)
    assert r["promo_min_qty"] == 2 and r["effective_unit_price_eur"] == 7.74


def test_euro_off_promo():
    r = delhaize.to_listing(_promo("- €4", price=12.99), today=TODAY)
    assert r["price_eur"] == 8.99 and r["regular_price_eur"] == 12.99 and r["promo_type"] == "amount"


def test_future_promo_keeps_shelf_price():
    r = delhaize.to_listing(_promo("-25%", start="29/12/2026 23:00:00"), today=TODAY)
    assert r["price_eur"] == 8.99 and "regular_price_eur" not in r and r["effective_unit_price_eur"] == 6.74


def test_unknown_or_hidden_promo_ignored():
    assert "promo_type" not in delhaize.to_listing(_promo("Gratis glas"), today=TODAY)
    hidden = _promo("-25%")
    hidden["potentialPromotions"][0]["toDisplay"] = False
    assert "promo_type" not in delhaize.to_listing(hidden, today=TODAY)


def test_promo_records_valid():
    for d in ("-25%", "2+1 gratis", "2de tegen -50%", "- €4", "- €2.5 voor 2"):
        assert validate_listing(delhaize.to_listing(_promo(d, price=12.99), today=TODAY)) == []


def test_bag_in_box_volume_and_colour_from_category():
    p = {**_SAMPLE, "name": "Vinho Regional Lisboa", "manufacturerName": "Bons Ventos", "description": None,
         "url": "/nl/shop/Wijn-and-bubbels/Bag-in-box/Vinho-Regional-Lisboa/p/S2021091300577730000",
         "price": {"value": 14.99, "supplementaryPriceLabel2": "3 l"},
         "categories": [{"code": "v2WINREDBIB", "name": "Bag in box"}]}
    rec = delhaize.to_listing(p, today=TODAY)
    assert rec["volume_ml"] == 3000 and rec["wine_type"] == "red"


def test_alcohol_free_colour_from_title():
    p = {**_SAMPLE, "name": "0 % alcoholvrije wijn Rosé", "manufacturerName": "Edenvine", "categories": [],
         "url": "/nl/shop/Wijn-and-bubbels/Alcoholvrije-wijnen-and-bubbels/Wijnen/0-alcoholvrije-wijn-Rose/p/1"}
    rec = delhaize.to_listing(p, today=TODAY)
    assert rec["wine_type"] == "rose" and rec["is_alcohol_free"] is True
