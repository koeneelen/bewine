"""Ingest JSONL files that external collectors drop in `incoming/<store>/<YYYY-MM-DD>.jsonl`.

Each file is the store's full range on the day in its name: listings missing from it are marked gone.
A line that fails validation keeps that wine's previous record, so a scraper bug can't delist it.
"""

from __future__ import annotations

import json
import re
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


def ingest_dir(incoming: Path, data_dir: Path, day: str | None = None, *, min_ok: int | None = None,
               shrink_guard: bool = True) -> IngestReport:
    default_day = day or brussels_today()
    rep = IngestReport()
    kind_dir = data_dir / "listings"
    for store_dir in sorted(p for p in incoming.iterdir() if p.is_dir() and not p.name.startswith("_")):
        store = store_dir.name
        spec = STORES.get(store)
        for f in sorted(store_dir.glob("*.jsonl")):
            fday = f.stem if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.stem) else default_day
            _, status = replay_deltas(kind_dir)
            last = (status.get((store, "wine")) or {}).get("last_ok")
            if last and fday < last:
                rep.rejected.append((str(f), 0, f"whole file skipped: {fday} is older than the latest data ({last})"))
                continue
            prev, _ = replay_deltas(kind_dir, before_date=fday)
            good: dict[tuple[str, str, str], dict] = {}
            kept: list[str] = []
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
                if not problems and rec["store"] != store:
                    problems = [f"store: '{rec['store']}' in folder '{store}'"]
                if problems:
                    rep.rejected.append((str(f), n, "; ".join(problems)))
                    key = (store, "wine", str(rec.get("sku")))
                    if key in prev:
                        kept.append(key)
                    continue
                r = normalize_listing(rec)
                good[(r["store"], "wine", r["sku"])] = r
            n_good = len(good)
            for key in kept:
                good.setdefault(key, prev[key])
            prev_n = sum(1 for k in prev if k[0] == store)
            floor = min_ok if min_ok is not None else (spec.min_ok if spec else 10)
            ok, why = check_shrink_guard(prev_n, len(good), min_ok=floor, min_ratio=spec.min_ratio if spec else 0.5)
            if shrink_guard and not ok:
                rep.rejected.append((str(f), 0, f"whole file skipped: {why}"))
                continue
            write_daily_delta(kind_dir, fday, good, touched_scopes={(store, "wine")},
                              status_lines=[{"store": store, "drink": "wine", "seen": len(good)}])
            rep.accepted += n_good
            done = incoming / "_done" / store / f.name
            done.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(done))
    return rep
