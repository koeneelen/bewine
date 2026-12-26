import dataclasses
import argparse
import sys
import types
from pathlib import Path

import pytest

from bewine import cli
from bewine.delta import replay_deltas, write_daily_delta
from bewine.stores import collect_store, stores_for_drink
from bewine.stores.registry import STORES


def _args(tmp_path: Path, **kw) -> argparse.Namespace:
    base = dict(drink="wine", stores=None, mode=None, date="2026-12-25", data_dir=str(tmp_path),
                workers=2, no_cache=False, no_shrink_guard=False)
    return argparse.Namespace(**(base | kw))


def test_registry_ids():
    assert set(STORES) == {"aldi", "lidl", "ah", "colruyt", "delhaize", "carrefour"}
    assert {k for k, s in STORES.items() if s.mode == "auto"} == {"aldi", "lidl", "ah", "carrefour", "colruyt", "delhaize"}
    assert STORES["colruyt"].branch_aware
    assert stores_for_drink("wine") == ("aldi", "lidl", "ah", "carrefour", "colruyt", "delhaize")


def test_collect_external_raises(monkeypatch):
    # every store is built-in now; an owner-fed store would be registered like this
    monkeypatch.setitem(STORES, "colruyt", dataclasses.replace(STORES["colruyt"], mode="external", module=None))
    with pytest.raises(ValueError, match="external: deliver files to incoming/colruyt/"):
        collect_store("colruyt")


def _fake_module(monkeypatch, recs):
    mod = types.ModuleType("bewine_fake_store")
    mod.collect = lambda: recs
    monkeypatch.setitem(sys.modules, "bewine_fake_store", mod)
    monkeypatch.setitem(STORES, "aldi", STORES["aldi"].__class__(
        "aldi", "Aldi", "auto", False, "bewine_fake_store", "https://www.aldi.be", min_ok=1))


def test_collect_dispatches(monkeypatch, tmp_path):
    _fake_module(monkeypatch, [
        {"store": "aldi", "sku": "1", "title": "Rioja", "price_eur": 5.99},
        {"store": "aldi", "sku": "2", "title": "Bad", "price_eur": "5,99"},
    ])
    assert cli.cmd_collect(_args(tmp_path, stores=["aldi"])) == 0
    state, _ = replay_deltas(tmp_path / "listings")
    assert list(state) == [("aldi", "wine", "1")]


def test_collect_empty_store_does_not_wipe(monkeypatch, tmp_path):
    recs = {("aldi", "wine", str(i)): {"store": "aldi", "drink": "wine", "sku": str(i), "title": f"W{i}", "price_eur": 5.0}
            for i in range(100)}
    write_daily_delta(tmp_path / "listings", "2026-12-24", recs, touched_scopes={("aldi", "wine")},
                      status_lines=[{"store": "aldi", "drink": "wine", "seen": 100}])
    _fake_module(monkeypatch, [{"store": "aldi", "sku": str(i), "title": "W", "price_eur": 5.0} for i in range(3)])
    assert cli.cmd_collect(_args(tmp_path, stores=["aldi"])) != 0
    state, _ = replay_deltas(tmp_path / "listings")
    assert len(state) == 100


def test_collect_mode_auto_skips_external(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(cli, "collect_store", lambda store, drink="wine", **kw: seen.append(store) or [])
    cli.cmd_collect(_args(tmp_path, mode="auto", no_shrink_guard=True))
    assert sorted(seen) == ["ah", "aldi", "carrefour", "colruyt", "delhaize", "lidl"]


def test_collect_all_invalid_rows_fails(monkeypatch, tmp_path):
    _fake_module(monkeypatch, [{"store": "aldi", "sku": "1", "title": "Bad", "price_eur": "5,99"}])
    assert cli.cmd_collect(_args(tmp_path, stores=["aldi"])) != 0
