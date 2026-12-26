"""Belgian stores bewine knows about."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Store:
    id: str
    name: str
    mode: Literal["auto", "external"]
    branch_aware: bool
    module: str | None
    url: str
    min_ok: int = 10  # shrink-guard floor: fewer listings than this is treated as a broken scrape
    min_ratio: float = 0.5  # shrink guard: below this share of the previous count is a broken scrape


STORES: dict[str, Store] = {
    s.id: s
    for s in (
        Store("aldi", "Aldi", "auto", False, "bewine.stores.be.aldi", "https://www.aldi.be"),
        Store("lidl", "Lidl", "auto", False, "bewine.stores.be.lidl", "https://www.lidl.be", min_ok=0, min_ratio=0.0),  # promos only: count swings
        Store("ah", "Albert Heijn", "auto", False, "bewine.stores.be.ah", "https://www.ah.be"),
        Store("carrefour", "Carrefour", "auto", False, "bewine.stores.be.carrefour", "https://www.carrefour.be"),
        Store("colruyt", "Colruyt", "auto", True, "bewine.stores.be.colruyt", "https://www.colruyt.be"),
        Store("delhaize", "Delhaize", "auto", False, "bewine.stores.be.delhaize", "https://www.delhaize.be"),
    )
}
KNOWN_STORES = set(STORES)
