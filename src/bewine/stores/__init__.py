"""Store collectors for Belgian supermarket wine."""

from __future__ import annotations

import importlib
from typing import Any

from bewine.stores.registry import STORES


def collect_store(store_id: str, drink: str = "wine", **_kw: Any) -> list[dict[str, Any]]:
    """Run one store's built-in collector."""
    store = STORES[store_id]
    if store.mode == "external" or not store.module:
        raise ValueError(f"store '{store_id}' is external: deliver files to incoming/{store_id}/")
    return importlib.import_module(store.module).collect()


def stores_for_drink(drink: str) -> tuple[str, ...]:
    if drink != "wine":
        raise ValueError(f"Unsupported drink scope: {drink!r}")
    return tuple(k for k, s in STORES.items() if s.mode == "auto")
