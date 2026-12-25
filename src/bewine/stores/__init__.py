"""Store collectors for Belgian supermarket wine."""

from __future__ import annotations

from typing import Any


def collect_store(store: str, drink: str = "wine", **_kw: Any) -> list[dict[str, Any]]:
    """Collect normalized listings for one store."""
    raise KeyError(f"unknown store: {store!r}")


def stores_for_drink(drink: str) -> tuple[str, ...]:
    if drink != "wine":
        raise ValueError(f"Unsupported drink scope: {drink!r}")
    return ()
