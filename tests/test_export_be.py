import json
from pathlib import Path

from bewine.delta import write_daily_delta
from bewine.export_wine import build_wine_site


def _w(kind_dir, day, recs):
    stores = {r["store"] for r in recs}
    write_daily_delta(kind_dir, day, {(r["store"], "wine", r["sku"]): r | {"drink": "wine"} for r in recs},
                      touched_scopes={(s, "wine") for s in stores},
                      status_lines=[{"store": s, "drink": "wine", "seen": 1} for s in stores])


def _match(store, sku, vid, **kw):
    return {"store": store, "sku": sku, "sellable_wine": True, "color": "red", "vivino_wine_id": vid,
            "vivino_rating": 3.9, "vivino_ratings_count": 500, "vivino_name": f"Wine {vid}"} | kw


def _build(tmp_path, listings, matches, today="2026-12-25", day="2026-12-25"):
    _w(tmp_path / "data" / "listings", day, listings)
    _w(tmp_path / "data" / "matches", day, matches)
    summary = build_wine_site(data_dir=tmp_path / "data", out_dir=tmp_path / "out", today_nl=today)
    rows = []
    for f in ("wines-frontier.json", "wines-supermarkets.json", "wines-extra.json"):
        rows += json.loads((tmp_path / "out" / f).read_text(encoding="utf-8"))["wines"]
    return summary, {(r["store"], str(r["sku"])): r for r in rows}


def test_summary_lists_belgian_stores_with_last_updated(tmp_path):
    _w(tmp_path / "data" / "listings", "2026-12-20", [{"store": "delhaize", "sku": "S1", "title": "Rioja", "price_eur": 9.99}])
    _w(tmp_path / "data" / "matches", "2026-12-20", [_match("delhaize", "S1", 1)])
    summary, rows = _build(tmp_path, [{"store": "aldi", "sku": "1", "title": "Primitivo", "price_eur": 7.99}],
                           [_match("aldi", "1", 2)])
    assert summary["stores"]["aldi"] == {"count": 1, "rated": 1, "last_updated": "2026-12-25"}
    assert summary["stores"]["delhaize"]["last_updated"] == "2026-12-20"
    assert summary["extra_skus"] == 0  # every Belgian store is a supermarket


def test_export_keeps_out_of_stock(tmp_path):
    _, rows = _build(tmp_path, [{"store": "carrefour", "sku": "9", "title": "St Emilion", "price_eur": 14.99, "in_stock": False}],
                     [_match("carrefour", "9", 3)])
    assert rows[("carrefour", "9")]["in_stock"] is False


def test_export_uses_effective_price_for_multibuy(tmp_path):
    lst = {"store": "ah", "sku": "30538", "title": "Undurraga Cabernet", "price_eur": 5.59, "volume_ml": 750,
           "promo_type": "multibuy", "promo_label": "1+1 gratis", "promo_min_qty": 2, "effective_unit_price_eur": 2.79,
           "promo_start": "2026-12-21", "promo_end": "2026-12-27"}
    _, rows = _build(tmp_path, [lst], [_match("ah", "30538", 4)])
    r = rows[("ah", "30538")]
    assert r["price_per_75cl_eur"] == 2.79 and r["multibuy_effective_unit_eur"] == 2.79
    assert r["min_qualifying_qty"] == 2 and r["discount_desc"] == "1+1 gratis" and r["price_eur"] == 5.59
    assert "ah_sku" not in r  # no Dutch AH basket button


def test_export_ignores_uncounted_promo(tmp_path):
    lst = {"store": "carrefour", "sku": "7", "title": "Petit Chablis", "price_eur": 9.99, "promo_label": "-10% voor 24",
           "promo_type": "percent", "promo_min_qty": 24, "effective_unit_price_eur": 8.99, "promo_counted": False}
    _, rows = _build(tmp_path, [lst], [_match("carrefour", "7", 5)])
    r = rows[("carrefour", "7")]
    assert r["price_per_75cl_eur"] == 9.99 and "discount_desc" not in r and "min_qualifying_qty" not in r


def test_export_future_single_promo_is_upcoming(tmp_path):
    lst = {"store": "ah", "sku": "139788", "title": "Fantini Primitivo", "price_eur": 6.49, "regular_price_eur": 6.49,
           "promo_type": "price", "promo_label": "voor 3.99", "effective_unit_price_eur": 3.99, "promo_start": "2026-12-28"}
    _, rows = _build(tmp_path, [lst], [_match("ah", "139788", 6)])
    r = rows[("ah", "139788")]
    assert r["price_eur"] == 6.49 and r["price_per_75cl_eur"] == 6.49
    assert r["upcoming_bonus"]["price_eur"] == 3.99 and r["upcoming_bonus"]["start_date"] == "2026-12-28"


def test_export_active_single_promo(tmp_path):
    lst = {"store": "delhaize", "sku": "S2", "title": "Faustino I", "price_eur": 11.99, "regular_price_eur": 19.99,
           "promo_type": "percent", "promo_label": "-40%", "promo_end": "2027-01-06"}
    _, rows = _build(tmp_path, [lst], [_match("delhaize", "S2", 7)])
    r = rows[("delhaize", "S2")]
    assert r["price_eur"] == 11.99 and r["promo_price_eur"] == 11.99 and r["regular_price_eur"] == 19.99
    assert r["bonus_end_date"] == "2027-01-06"


def test_aldi_two_pack_price_per_75cl(tmp_path):
    from datetime import date

    from bewine.stores.be import aldi

    page = (Path(__file__).parent / "fixtures" / "aldi" / "rode-wijn.html").read_text(encoding="utf-8")
    pack = next(r for r in aldi.parse_tiles(page, "red", today=date(2026, 12, 25)) if r["sku"] == "3001670")
    _, rows = _build(tmp_path, [pack], [_match("aldi", "3001670", 8)])
    assert rows[("aldi", "3001670")]["price_per_75cl_eur"] == 11.99


def test_wines_all_includes_unrated(tmp_path):
    summary, _ = _build(tmp_path, [{"store": "aldi", "sku": "1", "title": "Primitivo", "price_eur": 7.99, "volume_ml": 750},
                                   {"store": "aldi", "sku": "2", "title": "Unknown red", "price_eur": 4.99, "volume_ml": 750}],
                        [_match("aldi", "1", 7)])
    rows = {str(r["sku"]): r for r in json.loads((tmp_path / "out" / "wines-all.json").read_text(encoding="utf-8"))["wines"]}
    assert set(rows) == {"1", "2"} and rows["1"]["rating"] == 3.9 and "rating" not in rows["2"]
    assert summary["all_skus"] == 2


def test_dropped_store_history_is_not_published(tmp_path):
    # a store taken out of the registry keeps its old data lines, but the site must not show them
    _w(tmp_path / "data" / "listings", "2026-12-20", [{"store": "gone", "sku": "1", "title": "Old", "price_eur": 5.0}])
    summary, rows = _build(tmp_path, [{"store": "aldi", "sku": "1", "title": "Primitivo", "price_eur": 7.99}],
                           [_match("aldi", "1", 5)])
    assert {st for st, _ in rows} == {"aldi"}
    assert "gone" not in summary["by_store"] and "gone" not in summary["store_freshness"]
