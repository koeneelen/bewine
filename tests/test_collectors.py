"""Unit tests for store collector wiring, shrink guard edge cases, and classifier batch resilience."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from bewine import classify, cli
from bewine.delta import replay_deltas, write_daily_delta


def test_classify_pending_wines_isolates_failed_batch(monkeypatch: Any, tmp_path: Path) -> None:
    listings = {
        ("ah", "wine", f"{i}"): {
            "store": "ah",
            "drink": "wine",
            "sku": f"{i}",
            "title": f"Test Wine {i}",
            "price_eur": 7.99,
        }
        for i in range(4)
    }
    write_daily_delta(
        tmp_path / "listings",
        "2026-12-02",
        listings,
        touched_scopes={("ah", "wine")},
        status_lines=[{"store": "ah", "drink": "wine", "seen": 4}],
    )

    monkeypatch.setenv("BEWINE_LLM_URL", "https://example.test/v1")
    monkeypatch.setenv("BEWINE_LLM_MODEL", "test-model")
    monkeypatch.setenv("BEWINE_LLM_API_KEY", "test-key")
    monkeypatch.setattr(classify.vivino, "search_batch", lambda queries, hits=8: {})

    def fake_llm(payload: list[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
        if any(item["sku"] == "2" for item in payload):
            raise RuntimeError("simulated 502")
        return [
            {
                "store": item["store"],
                "sku": item["sku"],
                "sellable_wine": True,
                "color": "red",
                "volume_ml": 750,
                "own_label": True,
                "vivino_wine_id": None,
                "main_grape": None,
                "confidence": "high",
            }
            for item in payload
        ]

    monkeypatch.setattr(classify, "_call_openai_compat", fake_llm)
    summary = classify.classify_pending_wines(
        data_dir=tmp_path,
        day="2026-12-02",
        batch_size=2,
        workers=2,
    )
    assert summary["pending"] == 4
    assert summary["classified"] == 2
    assert summary["failed_batches"] == 1

    matches, _ = replay_deltas(tmp_path / "matches", drink="wine")
    assert ("ah", "wine", "0") in matches
    assert ("ah", "wine", "1") in matches
    assert ("ah", "wine", "2") not in matches


def test_cmd_collect_runs_stores_in_parallel_and_passes_cached_records(monkeypatch: Any, tmp_path: Path) -> None:
    import threading
    import time

    write_daily_delta(
        tmp_path / "listings",
        "2026-12-01",
        {
            ("ah", "wine", "1"): {"store": "ah", "drink": "wine", "sku": "1", "title": "A", "price_eur": 7.0},
            ("dirk", "wine", "2"): {"store": "dirk", "drink": "wine", "sku": "2", "title": "D", "price_eur": 6.0},
        },
        touched_scopes={("ah", "wine"), ("dirk", "wine")},
        status_lines=[
            {"store": "ah", "drink": "wine", "seen": 1},
            {"store": "dirk", "drink": "wine", "seen": 1},
        ],
    )

    active = 0
    max_active = 0
    lock = threading.Lock()
    received_caches: dict[str, set[str]] = {}

    def fake_collect(store: str, drink: str, *, cached_br: Any = None, cached_records: Any = None) -> list[dict[str, Any]]:
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            received_caches[store] = set((cached_records or {}).keys())
        time.sleep(0.12)
        with lock:
            active -= 1
        return [
            {"store": store, "drink": drink, "sku": f"{i}", "title": f"{store} {i}", "price_eur": 8.0}
            for i in range(12)
        ]

    monkeypatch.setattr(cli, "collect_store", fake_collect)
    monkeypatch.setattr(cli, "stores_for_drink", lambda drink: ("ah", "dirk"))
    rc = cli.cmd_collect(
        argparse.Namespace(
            drink="wine",
            stores=["ah", "dirk"],
            date="2026-12-02",
            data_dir=str(tmp_path),
            workers=4,
            no_cache=False,
            no_shrink_guard=False,
        )
    )
    assert rc == 0
    assert max_active == 2
    assert received_caches == {"ah": {"1"}, "dirk": {"2"}}


