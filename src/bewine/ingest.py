"""Ingest JSONL files that external collectors drop in `incoming/<store>/<YYYY-MM-DD>.jsonl`.

Each file is the store's full range for that day: listings missing from it are marked gone.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from bewine.delta import brussels_today, check_shrink_guard, replay_deltas, write_daily_delta
from bewine.schema import normalize_listing, validate_listing
from bewine.stores.registry import STORES


@dataclass
class IngestReport:
    accepted: int = 0
    rejected: list[tuple[str, int, str]] = field(default_factory=list)  # (file, line, reason)


def ingest_dir(incoming: Path, data_dir: Path, day: str | None = None, *, min_ok: int | None = None) -> IngestReport:
    day = day or brussels_today()
    rep = IngestReport()
    kind_dir = data_dir / "listings"
    prev, _ = replay_deltas(kind_dir, before_date=day)
    for store_dir in sorted(p for p in incoming.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for f in sorted(store_dir.glob("*.jsonl")):
            good: dict[tuple[str, str, str], dict] = {}
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as e:
                    rep.rejected.append((str(f), n, f"not JSON: {e.msg}"))
                    continue
                if not isinstance(rec, dict):
                    rep.rejected.append((str(f), n, "not a JSON object"))
                    continue
                problems = validate_listing(rec)
                if not problems and rec["store"] != store_dir.name:
                    problems = [f"store: '{rec['store']}' in folder '{store_dir.name}'"]
                if problems:
                    rep.rejected.append((str(f), n, "; ".join(problems)))
                    continue
                r = normalize_listing(rec)
                good[(r["store"], "wine", r["sku"])] = r
            store = store_dir.name
            prev_n = sum(1 for k in prev if k[0] == store)
            floor = min_ok if min_ok is not None else (STORES[store].min_ok if store in STORES else 10)
            ok, why = check_shrink_guard(prev_n, len(good), min_ok=floor)
            if not ok:
                rep.rejected.append((str(f), 0, f"whole file skipped: {why}"))
                continue
            write_daily_delta(kind_dir, day, good, touched_scopes={(store, "wine")},
                              status_lines=[{"store": store, "drink": "wine", "seen": len(good)}])
            rep.accepted += len(good)
            done = incoming / "_done" / store / f.name
            done.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(done))
    return rep
