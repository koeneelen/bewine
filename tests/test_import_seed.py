import importlib.util
import json
from pathlib import Path

import pytest

from bewine.schema import validate_listing

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "seed"
_spec = importlib.util.spec_from_file_location("import_seed", ROOT / "scripts" / "import_seed.py")
seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed)


def _rows(name, store=None):
    d = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    return {r["p"]["technicalArticleNumber"]: r for r in d["enriched"]}, set(d["wrong"])


def test_colruyt_listing_and_match():
    rows, wrong = _rows("colruyt")
    listing, match = seed.from_store_enriched(rows["1458767"], "colruyt", wrong)
    assert validate_listing(listing) == []
    assert listing["sku"] == "1458767" and listing["branch_id"] == "901"
    assert (listing["price_eur"], listing["effective_unit_price_eur"], listing["promo_min_qty"]) == (7.99, 5.99, 6)
    assert listing["promo_type"] == "percent" and listing["promo_end"] == "2026-12-31"
    assert match["vivino_wine_id"] == 1408608 and match["vivino_ratings_count"] == 5214
    assert match["vivino_rating"] == 3.3 and match["confidence"] == "medium"


def test_volume_price_qty_from_label():
    rows, wrong = _rows("colruyt")
    listing, _ = seed.from_store_enriched(rows["4948292"], "colruyt", wrong)
    assert "promo_type" not in listing
    vp, _ = seed.from_store_enriched(rows["1008277"], "colruyt", set())
    assert vp["promo_type"] == "volume_price" and vp["promo_min_qty"] == 6 and vp["effective_unit_price_eur"] == 5.33


def test_wrong_listed_sku_gives_override_not_match():
    rows, wrong = _rows("colruyt")
    listing, match = seed.from_store_enriched(rows["1008277"], "colruyt", wrong)
    assert match is None
    assert seed.override_for(listing) == {"store": "colruyt", "sku": "1008277", "vivino_id": None,
                                          "reason": "hand-checked wrong match 2026-12"}


def test_ah_future_promo_and_multibuy():
    rows, wrong = _rows("ah")
    fut, _ = seed.from_store_enriched(rows["AH139788"], "ah", wrong)
    assert fut["sku"] == "139788" and fut["price_eur"] == 6.49 and fut["promo_start"] == "2026-12-28"
    assert fut["effective_unit_price_eur"] == 3.99 and fut["promo_type"] == "price"
    mb, _ = seed.from_store_enriched(rows["AH30538"], "ah", wrong)
    assert (mb["promo_type"], mb["promo_min_qty"], mb["effective_unit_price_eur"]) == ("multibuy", 2, 2.79)


def test_carrefour_unrealistic_tier_and_stock():
    rows, wrong = _rows("carrefour")
    l, m = seed.from_store_enriched(rows["CF07141616"], "carrefour", wrong)
    assert l["promo_counted"] is False and l["promo_end"] == "2027-12-31" and l["sku"] == "07141616"
    assert m is None  # hand-checked seed match was "Grande Réserve": the tier rule drops it
    out, _ = seed.from_store_enriched(rows["CF05056794"], "carrefour", wrong)
    assert out["in_stock"] is False
    two, _ = seed.from_store_enriched(rows["CF05119154"], "carrefour", wrong)
    assert two["promo_min_qty"] == 3 and two["promo_end"] == "2027-01-05" and "promo_counted" not in two
    assert seed.from_store_enriched(rows["CF05119154"], "carrefour", wrong)[1]["vivino_wine_id"] == 5956


def test_low_rating_count_gives_no_match():
    rows, _ = _rows("carrefour")
    r = dict(rows["CF05119154"], v=dict(rows["CF05119154"]["v"], nrat=24))
    assert seed.from_store_enriched(r, "carrefour", set())[1] is None


def test_aldi_lidl_matches_only():
    rows, wrong = _rows("aldilidl")
    pairs = [seed.from_store_enriched(r, None, wrong) for r in rows.values()]
    stores = {lst["store"]: (lst["sku"], m) for lst, m in pairs}
    assert stores["aldi"][0] in ("0656", "4981") and stores["lidl"][0] == "10034352"


def test_delhaize_by_header_and_producer_check():
    pytest.importorskip("openpyxl")  # one-off seed import; CI installs only pytest
    pairs = seed.from_delhaize_xlsx(FIX / "delhaize.xlsx")
    by = {lst["sku"]: (lst, m) for lst, m in pairs}
    assert set(by) == {"S2021072700313850097", "S2026071500979630000", "S2023041200695290000"}
    ulysses, m = by["S2021072700313850097"]
    assert m is None  # Delhaize "Ulysses" matched as Caymus: producer not in the Vivino name
    cecchi, m = by["S2026071500979630000"]
    assert m["vivino_wine_id"] > 0 and cecchi["promo_min_qty"] == 3 and cecchi["promo_end"] == "2027-01-06"
    assert cecchi["effective_unit_price_eur"] == 16.66 and cecchi["price_eur"] == 24.99
    assert by["S2023041200695290000"][1] is None  # red Anjou vs Cabernet d'Anjou Rosé
    for lst, _ in pairs:
        assert validate_listing(lst) == []
