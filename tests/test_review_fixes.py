"""Regression tests for the final review of plan 1."""

import argparse
import json
import math
import subprocess
from pathlib import Path

from bewine import cli
from bewine.delta import replay_deltas, write_daily_delta
from bewine.export_wine import build_wine_site
from bewine.ingest import ingest_dir
from bewine.match_rules import is_appellation_only, rule_violation
from bewine.schema import validate_listing

ROOT = Path(__file__).resolve().parents[1]


def _seed_listings(tmp_path, store, n, day="2026-12-20"):
    recs = {(store, "wine", str(i)): {"store": store, "drink": "wine", "sku": str(i), "title": f"W{i}", "price_eur": 5.0}
            for i in range(n)}
    write_daily_delta(tmp_path / "listings", day, recs, touched_scopes={(store, "wine")},
                      status_lines=[{"store": store, "drink": "wine", "seen": n}])


# 1 personal paths
def test_no_personal_paths_committed():
    # any Windows home path (C:\\Users\\<name>); built from pieces so this file doesn't match itself
    pattern = "[A-Za-z]:[\\\\/]" + "Users[\\\\/][A-Za-z]"
    out = subprocess.run(["git", "grep", "-n", "-E", pattern, "--", ".", ":!data"],
                         cwd=ROOT, capture_output=True, text=True).stdout
    assert out == ""


# 2 shrink guard
def test_lidl_promo_count_may_drop(monkeypatch, tmp_path):
    _seed_listings(tmp_path, "lidl", 3)
    monkeypatch.setattr(cli, "collect_store", lambda s, d="wine", **k: [{"store": "lidl", "sku": "9", "title": "X", "price_eur": 5.0}])
    args = argparse.Namespace(drink="wine", stores=["lidl"], mode="auto", date="2026-12-25", data_dir=str(tmp_path),
                              workers=1, no_cache=False, no_shrink_guard=False)
    assert cli.cmd_collect(args) == 0
    assert list(replay_deltas(tmp_path / "listings")[0]) == [("lidl", "wine", "9")]


def test_run_builds_when_one_store_fails(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli, "cmd_collect", lambda a: calls.append(("collect", getattr(a, "allow_partial", False))) or 0)
    monkeypatch.setattr(cli, "cmd_build", lambda a: calls.append(("build",)) or 0)
    cli.cmd_run(argparse.Namespace(drink="wine", stores=None, date="2026-12-25", data_dir=str(tmp_path), workers=1,
                                   no_cache=False, no_shrink_guard=False, no_classify=True, no_refresh=True, commit=False))
    assert calls == [("collect", True), ("build",)]


def test_ingest_no_shrink_guard_flag(tmp_path):
    _seed_listings(tmp_path / "data", "delhaize", 100)
    inc = tmp_path / "incoming" / "delhaize"
    inc.mkdir(parents=True)
    (inc / "2026-12-25.jsonl").write_text(json.dumps({"store": "delhaize", "sku": "1", "title": "R", "price_eur": 5.0}) + "\n",
                                          encoding="utf-8")
    assert cli.main(["--data-dir", str(tmp_path / "data"), "ingest", "--incoming", str(tmp_path / "incoming"),
                     "--no-shrink-guard"]) == 0
    assert len(replay_deltas(tmp_path / "data" / "listings")[0]) == 1


# 3 styles and tiers
def L(title, wt="sparkling"):
    return {"title": title, "wine_type": wt}


def test_semi_seco_vs_brut():
    assert "style" in (rule_violation(L("Cava semi-seco 75 cl"), {"name": "Cava Brut", "winery": "X", "type_id": 3}) or "")
    assert "style" in (rule_violation(L("Roséwijn demi-sec", "rose"), {"name": "Brut Rosé", "winery": "X", "type_id": 4}) or "")


def test_premier_cru_spellings_agree():
    assert rule_violation(L("Chablis 1er Cru Fourchaume", "white"), {"name": "Chablis Premier Cru Fourchaume", "winery": "X", "type_id": 2}) is None


# 4 appellation-only
def test_more_appellation_only_names():
    for t in ["Rioja Crianza", "Bordeaux Supérieur", "Côtes du Rhône Villages", "Vin de France Rouge",
              "Muscadet Sèvre et Maine sur Lie", "Petit Chablis", "Prosecco Spumante Extra Dry"]:
        assert is_appellation_only(t, None), t
    # Vivino lists house-brand wines ("Delhaize Merlot Pays d'Oc"), so a house brand counts as a producer
    assert not is_appellation_only("Delhaize Pays d'Oc Merlot", None)


def test_appellation_only_never_matches(tmp_path, monkeypatch):
    from bewine import classify
    write_daily_delta(tmp_path / "listings", "2026-12-25",
                      {("aldi", "wine", "1"): {"store": "aldi", "drink": "wine", "sku": "1", "title": "Chablis AOC 75cl", "price_eur": 9.0, "wine_type": "white"}},
                      touched_scopes={("aldi", "wine")}, status_lines=[{"store": "aldi", "drink": "wine", "seen": 1}])
    monkeypatch.setattr(classify.vivino, "search_batch", lambda qs, hits=8: {q: [{"id": 5, "name": "Chablis", "winery": "William Fèvre", "type_id": 2, "rating": 3.9, "ratings_count": 900}] for q in qs})
    monkeypatch.setattr(classify, "_call_openai_compat", lambda p, **k: [{"store": "aldi", "sku": "1", "vivino_wine_id": 5, "sellable_wine": True, "confidence": "high"}])
    classify.classify_pending_wines(data_dir=tmp_path, day="2026-12-25")
    assert replay_deltas(tmp_path / "matches")[0][("aldi", "wine", "1")].get("vivino_wine_id") is None


# 5 rejected line keeps the previous record
def test_rejected_line_does_not_delist(tmp_path):
    _seed_listings(tmp_path / "data", "delhaize", 12)
    inc = tmp_path / "incoming" / "delhaize"
    inc.mkdir(parents=True)
    lines = [{"store": "delhaize", "sku": str(i), "title": f"W{i}", "price_eur": 5.0} for i in range(11)]
    lines.append({"store": "delhaize", "sku": "11", "title": "W11", "price_eur": "4,99"})
    (inc / "2026-12-25.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    rep = ingest_dir(tmp_path / "incoming", tmp_path / "data")
    state = replay_deltas(tmp_path / "data" / "listings")[0]
    assert ("delhaize", "wine", "11") in state and state[("delhaize", "wine", "11")]["price_eur"] == 5.0
    assert rep.accepted == 11 and len(rep.rejected) == 1


# 6 NaN
def test_nan_and_infinite_prices_rejected():
    for bad in (math.nan, math.inf):
        assert "price_eur: must be a number" in validate_listing({"store": "aldi", "sku": "1", "title": "x", "price_eur": bad})


# 7 file-name date
def test_ingest_uses_file_date_and_refuses_stale(tmp_path):
    inc = tmp_path / "incoming" / "delhaize"
    inc.mkdir(parents=True)
    rows = "".join(json.dumps({"store": "delhaize", "sku": str(i), "title": f"W{i}", "price_eur": 5.0}) + "\n" for i in range(12))
    (inc / "2026-12-19.jsonl").write_text(rows, encoding="utf-8")
    ingest_dir(tmp_path / "incoming", tmp_path / "data", day="2026-12-21")
    assert (tmp_path / "data" / "listings" / "2026" / "2026-12-19.jsonl").exists()
    (inc / "2026-12-18.jsonl").write_text(rows, encoding="utf-8")
    rep = ingest_dir(tmp_path / "incoming", tmp_path / "data", day="2026-12-21")
    assert rep.accepted == 0 and "older" in rep.rejected[0][2]


# 8 + 9 export: listing volume wins, card-only promo
def _export(tmp_path, listing, match):
    for kind, rec in (("listings", listing), ("matches", match)):
        write_daily_delta(tmp_path / "data" / kind, "2026-12-25", {(rec["store"], "wine", rec["sku"]): rec | {"drink": "wine"}},
                          touched_scopes={(rec["store"], "wine")}, status_lines=[{"store": rec["store"], "drink": "wine", "seen": 1}])
    build_wine_site(data_dir=tmp_path / "data", out_dir=tmp_path / "out", today_nl="2026-12-25")
    rows = []
    for f in ("wines-frontier.json", "wines-supermarkets.json"):
        rows += json.loads((tmp_path / "out" / f).read_text(encoding="utf-8"))["wines"]
    return rows[0]


MATCH = {"store": "aldi", "sku": "1", "sellable_wine": True, "color": "red", "vivino_wine_id": 7, "vivino_rating": 3.9, "vivino_ratings_count": 500}


def test_listing_volume_beats_llm_volume(tmp_path):
    row = _export(tmp_path, {"store": "aldi", "sku": "1", "title": "Primitivo 2 x 75 cl", "price_eur": 23.98, "volume_ml": 1500},
                  MATCH | {"volume_ml": 750})
    assert row["price_per_75cl_eur"] == 11.99


def test_card_required_promo_is_not_the_till_price(tmp_path):
    row = _export(tmp_path, {"store": "delhaize", "sku": "1", "title": "Rioja", "price_eur": 7.99, "regular_price_eur": 9.99,
                             "promo_type": "amount", "promo_label": "-2€ met SuperPlus", "promo_card_required": True},
                  MATCH | {"store": "delhaize"})
    assert row["price_eur"] == 9.99 and row["card_price_eur"] == 7.99


def test_classifier_prompt_keeps_same_wine_packs():
    from bewine.classify import SYSTEM_PROMPT
    assert "2 x 75 cl" in SYSTEM_PROMPT


# 10 llms.txt
def test_llms_txt_is_bewine():
    text = (ROOT / "sites" / "bewine" / "llms.txt").read_text(encoding="utf-8")
    assert "jjpcodes" not in text and "Dutch" not in text and "Belgian" in text
