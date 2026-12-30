"""Single CLI entrypoint for collecting, matching, refreshing, building, and serving bewine."""

from __future__ import annotations

import argparse
import concurrent.futures
import functools
import http.server
import inspect
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from bewine.classify import classify_main_grapes, classify_pending_wines
from bewine.delta import (
    brussels_today,
    check_shrink_guard,
    default_data_dir,
    default_repo_root,
    listing_identity_hash,
    replay_deltas,
    write_daily_delta,
)
from bewine.export_wine import build_wine_site
from bewine.ratings import vivino
from bewine.schema import normalize_listing, validate_listing
from bewine.stores import collect_store, stores_for_drink
from bewine.stores.registry import STORES


def _drinks_from_arg(drink: str) -> list[str]:
    return ["wine"]


def _collect_one_store(
    store: str,
    drink: str,
    *,
    cached_br: dict[str, tuple[float | None, int | None]] | None = None,
    cached_records: dict[str, dict[str, Any]] | None = None,
    daily_refresh: bool = True,
) -> tuple[str, str, list[dict[str, Any]] | None, str | None, float]:
    t0 = time.perf_counter()
    try:
        sig = inspect.signature(collect_store)
        kwargs: dict[str, Any] = {"cached_br": cached_br}
        if "cached_records" in sig.parameters:
            kwargs["cached_records"] = cached_records
        if "daily_refresh" in sig.parameters:
            kwargs["daily_refresh"] = daily_refresh
        rows = collect_store(store, drink, **kwargs)
        return store, drink, rows, None, time.perf_counter() - t0
    except Exception as exc:
        return store, drink, None, f"{type(exc).__name__}: {exc}", time.perf_counter() - t0


def cmd_collect(args: argparse.Namespace) -> int:
    t_total = time.perf_counter()
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    day = args.date or brussels_today()
    drinks = _drinks_from_arg(args.drink)
    store_filter = {s.strip() for s in (args.stores or []) if s.strip()}
    workers = max(1, int(getattr(args, "workers", 24) or 24))
    use_cache = not bool(getattr(args, "no_cache", False))

    day_file = data_dir / "listings" / day[:4] / f"{day}.jsonl"
    prev_state, prev_status = replay_deltas(data_dir / "listings", before_date=day)
    if use_cache:
        if day_file.exists():
            cache_state, cache_status = replay_deltas(data_dir / "listings", up_to_date=day)
        else:
            cache_state, cache_status = prev_state, prev_status
    else:
        cache_state, cache_status = {}, {}

    prev_counts: dict[tuple[str, str], int] = {}
    for st, dr, _ in prev_state:
        prev_counts[(st, dr)] = prev_counts.get((st, dr), 0) + 1

    cache_by_scope: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    if use_cache:
        for (st, dr, sku), rec in cache_state.items():
            cache_by_scope.setdefault((st, dr), {})[sku] = rec

    new_records: dict[tuple[str, str, str], dict[str, Any]] = {}
    touched_scopes: set[tuple[str, str]] = set()
    status_lines: list[dict[str, Any]] = []
    failures = 0

    tasks: list[tuple[str, str]] = []
    for drink in drinks:
        for store in stores_for_drink(drink):
            if not store_filter or store in store_filter:
                tasks.append((store, drink))

    def _build_args(
        store: str, drink: str
    ) -> tuple[dict[str, tuple[float | None, int | None]] | None, dict[str, dict[str, Any]] | None, bool]:
        ran_today = cache_status.get((store, drink), {}).get("last_ok") == day
        scoped = cache_by_scope.get((store, drink)) if use_cache else None
        cached_br = None
        return cached_br, scoped, not ran_today

    scheduled_tasks = tasks

    results: list[tuple[str, str, list[dict[str, Any]] | None, str | None, float]] = []
    if workers <= 1 or len(tasks) <= 1:
        for store, drink in tasks:
            cbr, crecs, dref = _build_args(store, drink)
            results.append(_collect_one_store(store, drink, cached_br=cbr, cached_records=crecs, daily_refresh=dref))
    else:
        max_w = min(workers, len(tasks))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_w) as threads:
            futs = []
            for store, drink in scheduled_tasks:
                cbr, crecs, dref = _build_args(store, drink)
                futs.append(
                    threads.submit(
                        _collect_one_store,
                        store,
                        drink,
                        cached_br=cbr,
                        cached_records=crecs,
                        daily_refresh=dref,
                    )
                )
            for fut in concurrent.futures.as_completed(futs):
                results.append(fut.result())

    # Process results in deterministic task order so logs & deltas are reproducible
    order_idx = {pair: idx for idx, pair in enumerate(tasks)}
    results.sort(key=lambda r: order_idx[(r[0], r[1])])

    for store, drink, rows, err, elapsed in results:
        if err is not None or rows is None:
            failures += 1
            msg = err or "unknown error"
            print(f"[collect] FAIL {store}/{drink} ({elapsed:.1f}s): {msg}", file=sys.stderr)
            status_lines.append({"store": store, "drink": drink, "error": msg})
            continue

        by_store: dict[str, list[dict[str, Any]]] = {store: []}  # an all-invalid scrape still meets the guard
        for r in rows:
            problems = validate_listing(r)
            if problems:
                print(f"[collect] SKIP {store}/{r.get('sku')}: {'; '.join(problems)}", file=sys.stderr)
                continue
            by_store.setdefault(str(r["store"]), []).append(normalize_listing(r))

        for actual_store, srows in sorted(by_store.items()):
            prev_cnt = prev_counts.get((actual_store, drink), 0)
            spec = STORES.get(actual_store)
            ok, reason = check_shrink_guard(prev_cnt, len(srows), min_ok=spec.min_ok if spec else 10,
                                            min_ratio=spec.min_ratio if spec else 0.5)
            if not ok and not args.no_shrink_guard:
                failures += 1
                print(f"[collect] GUARD {actual_store}/{drink} ({elapsed:.1f}s): {reason}", file=sys.stderr)
                status_lines.append({"store": actual_store, "drink": drink, "error": f"shrink_guard: {reason}"})
                continue
            touched_scopes.add((actual_store, drink))
            status_lines.append({"store": actual_store, "drink": drink, "seen": len(srows)})
            for r in srows:
                key = (actual_store, drink, str(r["sku"]))
                new_records[key] = r
            print(f"[collect] OK   {actual_store}/{drink}: {len(srows)} listings ({elapsed:.1f}s)", file=sys.stderr)

    if touched_scopes or status_lines:
        out_path = write_daily_delta(
            data_dir / "listings",
            day,
            new_records,
            touched_scopes=touched_scopes,
            status_lines=status_lines,
        )
        print(f"[collect] Wrote {out_path} (total {time.perf_counter() - t_total:.1f}s)", file=sys.stderr)

    if failures:
        if getattr(args, "allow_partial", False) and touched_scopes:
            return 0
        return 1
    return 0


def cmd_classify(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    day = args.date or brussels_today()
    stores = set(args.stores) if args.stores else None
    drinks = _drinks_from_arg(args.drink)
    summary: dict[str, Any] = {}

    def _run_one(drink: str) -> tuple[str, dict[str, int]]:
        return drink, classify_pending_wines(
            data_dir=data_dir,
            day=day,
            limit=args.limit,
            stores=stores,
        )

    if len(drinks) <= 1:
        for drink in drinks:
            k, v = _run_one(drink)
            summary[k] = v
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(drinks)) as pool:
            for k, v in pool.map(_run_one, drinks):
                summary[k] = v

    print(json.dumps(summary, indent=2))
    return 0


def cmd_classify_grapes(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    day = args.date or brussels_today()
    summary = classify_main_grapes(
        data_dir=data_dir,
        day=day,
        limit=args.limit,
        batch_size=args.batch_size,
        workers=args.workers,
    )
    print(json.dumps(summary, indent=2))
    return 0


def _refresh_one_drink(data_dir: Path, day: str, drink: str) -> tuple[str, dict[str, int]]:
    matches, _ = replay_deltas(data_dir / "matches", drink=drink)
    matches = {k: v for k, v in matches.items() if k[0] in STORES}
    updated = {k: dict(v) for k, v in matches.items()}
    touched_scopes: set[tuple[str, str]] = set()
    changed = 0

    if drink == "wine":
        vids = [int(m["vivino_wine_id"]) for m in matches.values() if m.get("vivino_wine_id")]
        fresh = vivino.fetch_wines_by_ids(vids)
        for key, m in matches.items():
            vid = m.get("vivino_wine_id")
            if not vid or int(vid) not in fresh:
                continue
            f = fresh[int(vid)]
            old_r = round(float(m["vivino_rating"]), 2) if m.get("vivino_rating") is not None else None
            new_r = f.get("rating")
            old_c = int(m.get("vivino_ratings_count") or 0)
            new_c = int(f.get("ratings_count") or 0)
            crossed_threshold = (old_c < 100) != (new_c < 100)
            rating_changed = new_r is not None and (new_r != old_r or crossed_threshold)

            new_country = f.get("country")
            new_region = f.get("region")
            new_grapes = f.get("grapes") or []
            meta_changed = (
                (new_country and m.get("vivino_country") != new_country)
                or (new_region and m.get("vivino_region") != new_region)
                or (new_grapes and m.get("vivino_grapes") != new_grapes)
                or (len(new_grapes) == 1 and m.get("main_grape") != new_grapes[0])
            )

            if rating_changed or meta_changed:
                rec = dict(m)
                if rating_changed:
                    rec["vivino_rating"] = new_r
                    rec["vivino_ratings_count"] = new_c
                if new_country:
                    rec["vivino_country"] = new_country
                if new_region:
                    rec["vivino_region"] = new_region
                if new_grapes:
                    rec["vivino_grapes"] = new_grapes
                    if len(new_grapes) == 1:
                        rec["main_grape"] = new_grapes[0]
                        rec.pop("main_grape_checked", None)
                updated[key] = rec
                touched_scopes.add((key[0], drink))
                changed += 1
        drink_report = {"checked_ids": len(set(vids)), "changed_rows": changed}
    if touched_scopes:
        status_lines = [
            {"store": st, "drink": dr, "seen": sum(1 for k in updated if (k[0], k[1]) == (st, dr))}
            for st, dr in sorted(touched_scopes)
        ]
        write_daily_delta(
            data_dir / "matches",
            day,
            updated,
            touched_scopes=touched_scopes,
            status_lines=status_lines,
        )
    return drink, drink_report


def cmd_refresh_ratings(args: argparse.Namespace) -> int:
    """Refresh Vivino ratings and origin/grape metadata in bulk."""
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    day = args.date or brussels_today()
    drinks = _drinks_from_arg(args.drink)
    report: dict[str, Any] = {}

    if len(drinks) <= 1:
        for drink in drinks:
            k, v = _refresh_one_drink(data_dir, day, drink)
            report[k] = v
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(drinks)) as pool:
            for k, v in pool.map(lambda d: _refresh_one_drink(data_dir, day, d), drinks):
                report[k] = v

    print(json.dumps(report, indent=2))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    root = default_repo_root()
    out: dict[str, Any] = {}

    if args.site in ("wine", "all"):
        w_out = Path(args.out_dir) if args.out_dir and args.site == "wine" else root / "sites" / "bewine" / "data"
        out["wine"] = build_wine_site(data_dir=data_dir, out_dir=w_out)

    print(json.dumps(out, indent=2))
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    from bewine.ingest import ingest_dir

    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    incoming = Path(args.incoming)
    if not incoming.is_dir():
        print(f"[ingest] nothing to do: {incoming} does not exist", file=sys.stderr)
        return 0
    rep = ingest_dir(incoming, data_dir, day=args.date, shrink_guard=not args.no_shrink_guard)
    for f, n, why in rep.rejected:
        print(f"[ingest] REJECT {f}:{n}: {why}", file=sys.stderr)
    print(f"[ingest] accepted {rep.accepted}, rejected {len(rep.rejected)}", file=sys.stderr)
    return 1 if rep.rejected and not rep.accepted else 0


def cmd_serve(args: argparse.Namespace) -> int:
    root = default_repo_root()
    site_dir = root / "sites" / "bewine"
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site_dir))
    server = http.server.ThreadingHTTPServer((args.host, args.port), handler)
    print(f"Serving {site_dir} on http://{args.host}:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """End-to-end daily job: collect -> classify -> refresh ratings -> build -> optional git commit."""
    data_dir = Path(args.data_dir) if args.data_dir else default_data_dir()
    day = args.date or brussels_today()

    rc = cmd_collect(
        argparse.Namespace(
            drink=args.drink,
            stores=args.stores,
            date=day,
            data_dir=str(data_dir),
            workers=args.workers,
            no_cache=args.no_cache,
            no_shrink_guard=args.no_shrink_guard,
            allow_partial=True,  # one failing store must not stop the others from being published
        )
    )
    if rc != 0:
        return rc

    if not args.no_classify:
        cmd_classify(
            argparse.Namespace(
                drink=args.drink,
                stores=args.stores,
                date=day,
                data_dir=str(data_dir),
                limit=0,
            )
        )

    if not args.no_refresh:
        cmd_refresh_ratings(
            argparse.Namespace(
                drink=args.drink,
                date=day,
                data_dir=str(data_dir),
            )
        )

    site_arg = "wine"
    cmd_build(argparse.Namespace(site=site_arg, data_dir=str(data_dir), out_dir=None))

    if args.commit:
        root = default_repo_root()
        subprocess.run(["git", "-C", str(root), "add", "data/listings", "data/matches"], check=True)
        diff = subprocess.run(["git", "-C", str(root), "diff", "--cached", "--quiet"])
        if diff.returncode != 0:
            subprocess.run(
                ["git", "-C", str(root), "commit", "-m", f"data: daily scrape {day}"],
                check=True,
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bewine", description="bewine: Belgian supermarket wine pipeline and site builder.")
    p.add_argument("--data-dir", default=None, help="Override data directory (defaults to ./data or $BEWINE_DATA)")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("collect", help="Scrape store catalogues and append daily listing deltas")
    c.add_argument("--drink", choices=["wine"], default="wine")
    c.add_argument("--store", action="append", dest="stores", default=None, help="Limit to specific store(s)")
    c.add_argument("--mode", choices=["auto"], default="auto", help="Which stores to run: auto = all built-in collectors")
    c.add_argument("--date", default=None, help="Override YYYY-MM-DD delta date")
    c.add_argument("--workers", type=int, default=24, help="Concurrent store collectors (default: 24)")
    c.add_argument("--no-cache", action="store_true", help="Disable static metadata reuse from delta history")
    c.add_argument("--no-shrink-guard", action="store_true")
    c.add_argument(
        "--allow-partial",
        action="store_true",
        help="Exit 0 when at least one store succeeds even if other stores failed",
    )
    c.set_defaults(func=cmd_collect)

    cl = sub.add_parser("classify", help="Classify unseen/changed SKUs (LLM)")
    cl.add_argument("--drink", choices=["wine"], default="wine")
    cl.add_argument("--store", action="append", dest="stores", default=None)
    cl.add_argument("--date", default=None)
    cl.add_argument("--limit", type=int, default=0)
    cl.set_defaults(func=cmd_classify)

    cg = sub.add_parser("classify-grapes", help="Pick dominant main_grape for multi-grape matched wines via LLM")
    cg.add_argument("--date", default=None)
    cg.add_argument("--limit", type=int, default=0)
    cg.add_argument("--batch-size", type=int, default=40)
    cg.add_argument("--workers", type=int, default=6)
    cg.set_defaults(func=cmd_classify_grapes)

    rr = sub.add_parser("refresh-ratings", help="Refresh Vivino ratings for already-matched IDs")
    rr.add_argument("--drink", choices=["wine"], default="wine")
    rr.add_argument("--date", default=None)
    rr.set_defaults(func=cmd_refresh_ratings)

    b = sub.add_parser("build", help="Build static site JSON from git delta history")
    b.add_argument("--site", choices=["wine", "all"], default="all")
    b.add_argument("--out-dir", default=None, help="Override output directory when building a single site")
    b.set_defaults(func=cmd_build)

    ig = sub.add_parser("ingest", help="Validate and ingest drop-in files from external collectors")
    ig.add_argument("--incoming", default="incoming", help="Folder with <store>/<YYYY-MM-DD>.jsonl files")
    ig.add_argument("--date", default=None, help="Day for files whose name is not a YYYY-MM-DD date")
    ig.add_argument("--no-shrink-guard", action="store_true", help="Accept a file even if it is much smaller than the last one")
    ig.set_defaults(func=cmd_ingest)

    s = sub.add_parser("serve", help="Serve a built static site locally")
    s.add_argument("--site", choices=["wine"], default="wine")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)

    r = sub.add_parser("run", help="Run collect -> classify -> refresh-ratings -> build end-to-end")
    r.add_argument("--drink", choices=["wine"], default="wine")
    r.add_argument("--store", action="append", dest="stores", default=None)
    r.add_argument("--date", default=None)
    r.add_argument("--workers", type=int, default=24)
    r.add_argument("--no-cache", action="store_true")
    r.add_argument("--no-classify", action="store_true")
    r.add_argument("--no-refresh", action="store_true")
    r.add_argument("--no-shrink-guard", action="store_true")
    r.add_argument("--commit", action="store_true", help="Commit changed daily delta files to git")
    r.set_defaults(func=cmd_run)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
