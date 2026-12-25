import shutil
import subprocess
import sys
from pathlib import Path

from bewine.delta import replay_deltas
from bewine.ingest import ingest_dir
from bewine.schema import normalize_listing, validate_listing

FIX = Path(__file__).parent / "fixtures" / "incoming"
ROOT = Path(__file__).resolve().parents[1]

FULL = {
    "store": "aldi", "sku": "1142", "title": "Chateauneuf-du-Pape AOP Cellier des Princes 75 cl",
    "brand": "Cellier des Princes", "wine_type": "red", "is_alcohol_free": False, "size": "75 cl",
    "volume_ml": 750, "price_eur": 16.99, "regular_price_eur": 17.99, "in_stock": True,
    "branch_id": "901", "branch_name": "Ninove", "vintage": 2025, "country": "France",
    "region": "Rhone", "grape": "Grenache", "abv": 14.5, "image_url": "https://x/y.jpg",
    "product_url": "https://www.aldi.be/p/1142", "promo_type": "amount", "promo_label": "21.12 - 27.12",
    "promo_min_qty": 1, "effective_unit_price_eur": 16.99, "promo_start": "2026-12-21",
    "promo_end": "2026-12-27", "promo_card_required": False, "promo_counted": True,
}


def test_validate_ok():
    assert validate_listing(FULL) == []


def test_validate_problems():
    rec = dict(FULL)
    del rec["price_eur"]
    assert "price_eur: required" in validate_listing(rec)
    assert "price_eur: must be a number" in validate_listing(FULL | {"price_eur": "7,99"})
    assert "store: unknown store 'jumbo'" in validate_listing(FULL | {"store": "jumbo"})
    assert "price_eur: must be > 0" in validate_listing(FULL | {"price_eur": -1})
    assert validate_listing(FULL | {"promo_end": "27/12"}) == ["promo_end: must be a YYYY-MM-DD date"]
    assert validate_listing(FULL | {"price_eur": True}) == ["price_eur: must be a number"]


def test_normalize_drops_unknown_and_rounds():
    out = normalize_listing(FULL | {"junk": 1, "price_eur": 16.989999})
    assert "junk" not in out
    assert out["price_eur"] == 16.99
    assert out["drink"] == "wine"


def _incoming(tmp_path: Path) -> Path:
    inc = tmp_path / "incoming"
    shutil.copytree(FIX, inc)
    return inc


def test_ingest_partial_bad_file(tmp_path: Path):
    rep = ingest_dir(_incoming(tmp_path), tmp_path / "data", day="2026-12-25", min_ok=1)
    assert rep.accepted == 3
    assert [(Path(f).name, n) for f, n, _ in rep.rejected] == [("2026-12-25.jsonl", 2), ("2026-12-25.jsonl", 4)]
    state, _ = replay_deltas(tmp_path / "data" / "listings")
    assert sorted(k[2] for k in state) == ["1001", "1003", "1005"]
    assert (tmp_path / "incoming" / "_done" / "aldi" / "2026-12-25.jsonl").exists()


def test_ingest_idempotent(tmp_path: Path):
    ingest_dir(_incoming(tmp_path), tmp_path / "data", day="2026-12-25", min_ok=1)
    first, _ = replay_deltas(tmp_path / "data" / "listings")
    shutil.rmtree(tmp_path / "incoming")
    ingest_dir(_incoming(tmp_path), tmp_path / "data", day="2026-12-25", min_ok=1)
    second, _ = replay_deltas(tmp_path / "data" / "listings")
    assert first == second
    lines = (tmp_path / "data" / "listings" / "2026" / "2026-12-25.jsonl").read_text(encoding="utf-8").splitlines()
    skus = [ln for ln in lines if '"sku"' in ln]
    assert len(skus) == len(set(skus)) == 3


def test_ingest_rejects_shrunk_store(tmp_path: Path):
    ingest_dir(_incoming(tmp_path), tmp_path / "data", day="2026-12-24", min_ok=1)
    inc = tmp_path / "incoming2" / "aldi"
    inc.mkdir(parents=True)
    (inc / "2026-12-26.jsonl").write_text(
        '{"store": "aldi", "sku": "1001", "title": "Cotes du Rhone", "price_eur": 4.99}\n', encoding="utf-8"
    )
    rep = ingest_dir(tmp_path / "incoming2", tmp_path / "data", day="2026-12-26", min_ok=1)
    assert rep.accepted == 0
    assert "shrank" in rep.rejected[0][2]
    state, _ = replay_deltas(tmp_path / "data" / "listings")
    assert len(state) == 3
    assert (inc / "2026-12-26.jsonl").exists()  # left in place for a look


def test_example_collector_roundtrip(tmp_path: Path):
    out = tmp_path / "incoming" / "aldi" / "2026-12-25.jsonl"
    subprocess.run([sys.executable, str(ROOT / "examples" / "collector_example.py"), "--out", str(out)], check=True)
    rep = ingest_dir(tmp_path / "incoming", tmp_path / "data", day="2026-12-25", min_ok=1)
    assert rep.accepted == 2 and rep.rejected == []
