"""One-off: import the December 2026 manual scrapes as bewine's first data.

python scripts/import_seed.py --seed <bewine-seed-scratch> --delhaize-xlsx <Delhaize ... (v3).xlsx> --data-dir data

Aldi and Lidl are only seeded with matches and overrides: their live collectors parse packs and promos
better than the manual scrape did, so run `bewine collect` for their listings.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from bewine.delta import listing_identity_hash, write_daily_delta
from bewine.match_rules import _GENERIC, VIVINO_TYPES, _fold, rule_violation
from bewine.schema import normalize_listing, validate_listing
from bewine.stores.be.common import is_alcohol_free, parse_volume_ml

STORE_OF = {"Aldi": "aldi", "Lidl": "lidl", "Albert Heijn": "ah", "Carrefour": "carrefour"}
PREFIX = {"aldi": "A", "lidl": "L", "ah": "AH", "carrefour": "CF", "colruyt": ""}
TYPE_OF = {"Red": "red", "White": "white", "Rosé": "rose", "Sparkling": "sparkling", "Sweet": "sweet",
           "Fortified": "fortified", "Other": "other"}
MIN_RATINGS = 25
REASON = "seed 2026-12 (token match, hand-checked)"


def _iso(d: str | None) -> str | None:
    if not d:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        return d
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", d.strip())
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def _start(label: str) -> str | None:
    """'(vanaf maandag 28/12)' -> 2026-12-28 (scrapes were made in Dec 2026)."""
    m = re.search(r"vanaf\D{0,12}?(\d{1,2})/(\d{1,2})", label)
    return f"{2026 if int(m[2]) >= 6 else 2027}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def _qty(label: str) -> int | None:
    if m := re.search(r"(\d+)\s*\+\s*(\d+)", label):
        return int(m[1]) + int(m[2])
    if re.search(r"\b2(?:e|de)\b", label):
        return 2
    if m := re.search(r"(?:vanaf|voor)\s*(\d+)(?![.,\d])\s*(?:st\b|$)", label):
        return int(m[1])
    if m := re.search(r"\b(\d+)\s*voor\b", label):
        return int(m[1])
    return None


def promo_fields(label: str, normal: float, eff: float, qty: int | None) -> dict[str, Any]:
    """Listing price + promo fields from a shelf price, the effective per-unit price and the promo text."""
    label = (label or "").strip()
    qty = qty or _qty(label)
    start = _start(label)
    tier = re.search(r"-\d+%\s*voor\s*(\d+)", label)
    not_counted = bool(tier and int(tier[1]) > 6)
    out: dict[str, Any] = {"price_eur": normal, "regular_price_eur": normal}
    if not label or (eff >= normal - 0.005 and not not_counted):
        return out
    low = label.lower()
    if "volumeprijs" in low:
        kind = "volume_price"
    elif "%" in low:
        kind = "percent"
    elif (qty or 1) > 1:
        kind = "multibuy"
    elif "€" in low:
        kind = "amount"
    elif "voor" in low:
        kind = "price"
    else:
        kind = "amount"
    out.update(promo_type=kind, promo_label=label)
    if (qty or 1) == 1 and not start and eff < normal:
        out["price_eur"] = eff
    elif eff < normal:
        out["effective_unit_price_eur"] = round(eff, 2)
    if qty:
        out["promo_min_qty"] = qty
    if start:
        out["promo_start"] = start
    if not_counted:
        out["promo_counted"] = False
    return out


def _match(listing: dict, vid: Any, name: str, rating: Any, count: Any, *, type_id: int | None = None,
           region: str | None = None, grapes: str | None = None) -> dict | None:
    if not vid or not count or int(count) < MIN_RATINGS:
        return None
    if rule_violation(listing, {"name": name, "winery": "", "type_id": type_id}):
        return None
    g = [x.strip() for x in (grapes or "").split(",") if x.strip()]
    rec = {"store": listing["store"], "drink": "wine", "sku": listing["sku"],
           "listing_hash": listing_identity_hash(listing), "sellable_wine": True,
           "color": VIVINO_TYPES.get(type_id) or listing.get("wine_type") or "other",
           "volume_ml": listing.get("volume_ml"), "vivino_wine_id": int(vid), "vivino_name": name,
           "vivino_region": region, "vivino_grapes": g or None, "main_grape": g[0] if len(g) == 1 else None,
           "vivino_rating": rating, "vivino_ratings_count": int(count), "confidence": "medium", "reason": REASON}
    return {k: v for k, v in rec.items() if v is not None}


def from_store_enriched(row: dict, store: str | None, wrong: set[str]) -> tuple[dict, dict | None]:
    """Colruyt/Aldi/Lidl/AH/Carrefour enriched row -> (listing, match or None)."""
    store = store or STORE_OF[row["store"]]
    p, v = row["p"], row.get("v") or {}
    raw = str(p["technicalArticleNumber"])
    sku = raw[len(PREFIX[store]):] if raw.startswith(PREFIX[store]) else raw
    title = p.get("LongName") or p.get("name")
    normal = float(p["price"]["basicPrice"])
    rec: dict[str, Any] = {"store": store, "sku": sku, "title": title,
                           **promo_fields(row.get("promo") or "", normal, float(row.get("eff") or normal), row.get("qty"))}
    if p.get("brand"):
        rec["brand"] = p["brand"]
    if vol := parse_volume_ml(p.get("content") or title) or row.get("ml"):
        rec["volume_ml"] = vol
    if v.get("type") == "Alcohol-free" or is_alcohol_free(title):
        rec["is_alcohol_free"] = True
    elif v.get("type") in TYPE_OF:
        rec["wine_type"] = TYPE_OF[v["type"]]
    if end := _iso(row.get("ends")):
        rec["promo_end"] = end
    if store == "colruyt":
        rec.update(in_stock=bool(p.get("isAvailable", True)), branch_id="901", branch_name="Colruyt (placeId 901)")
    else:
        rec["in_stock"] = row.get("stock", "available") == "available"
    if img := row.get("img") or p.get("fullImage"):
        rec["image_url"] = img
    if row.get("url"):
        rec["product_url"] = row["url"]
    listing = normalize_listing(rec)
    match = None if raw in wrong else _match(listing, v.get("v_id"), v.get("v_name") or "", v.get("rating"),
                                             v.get("nrat"), type_id=v.get("v_type"), region=v.get("region"),
                                             grapes=row.get("grapes"))
    return listing, match


def override_for(listing: dict) -> dict:
    return {"store": listing["store"], "sku": listing["sku"], "vivino_id": None,
            "reason": "hand-checked wrong match 2026-12"}


def _producer_in(name_delhaize: str, vivino_name: str) -> bool:
    words = [w for w in _fold(name_delhaize.split("|")[0]).split() if len(w) >= 3 and w not in _GENERIC]
    target = f" {_fold(vivino_name)} "
    return bool(words) and all(f" {w} " in target for w in words)


def from_delhaize_xlsx(path: Path) -> list[tuple[dict, dict | None]]:
    import openpyxl  # only this one-off needs it

    ws = openpyxl.load_workbook(path)["All wines"]
    col = {ws.cell(1, c).value: c for c in range(1, ws.max_column + 1)}
    out = []
    for r in range(2, ws.max_row + 1):
        val = lambda h: ws.cell(r, col[h]).value  # noqa: E731
        link = ws.cell(r, col["Delhaize"]).hyperlink
        m = re.search(r"/p/(\w+)", link.target if link else "")
        name = val("Wine (Delhaize name)")
        if not m or not name or not val("Delhaize normal €"):
            continue
        vol = parse_volume_ml(val("Size")) or 750
        normal = float(val("Delhaize normal €"))
        pay75 = val("You pay €/75cl")
        eff = round(float(pay75) * vol / 750, 2) if isinstance(pay75, (int, float)) else normal
        rec: dict[str, Any] = {"store": "delhaize", "sku": m[1], "title": name.replace(" | ", " "),
                               "size": val("Size"), "volume_ml": vol, "in_stock": val("In stock (online)") == "yes",
                               "product_url": link.target,
                               **promo_fields((val("Promo") or "").replace("_", " "), normal, eff, None)}
        if val("Type") == "Alcohol-free" or is_alcohol_free(name):
            rec["is_alcohol_free"] = True
        elif val("Type") in TYPE_OF:
            rec["wine_type"] = TYPE_OF[val("Type")]
        if end := _iso(val("Promo ends")):
            rec["promo_end"] = end
        for src, dst in (("Country", "country"), ("Grapes", "grape")):
            if val(src):
                rec[dst] = str(val(src))
        listing = normalize_listing(rec)
        vlink = ws.cell(r, col["Vivino"]).hyperlink
        vm = re.search(r"/w/(\d+)", vlink.target if vlink else "")
        vname = val("Vivino matched as") or ""
        match = None
        if vm and _producer_in(name, vname):
            match = _match(listing, vm[1], vname, val("Vivino ★"), val("# ratings"),
                           region=val("Region (Vivino)"), grapes=val("Grapes"))
        out.append((listing, match))
    return out


def _write(kind_dir: Path, day: str, recs: list[dict]) -> None:
    by_store: dict[str, dict] = {}
    for rec in recs:
        by_store.setdefault(rec["store"], {})[(rec["store"], "wine", rec["sku"])] = rec
    for store, records in sorted(by_store.items()):
        write_daily_delta(kind_dir, day, records, touched_scopes={(store, "wine")},
                          status_lines=[{"store": store, "drink": "wine", "seen": len(records)}])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", required=True, type=Path)
    ap.add_argument("--delhaize-xlsx", required=True, type=Path)
    ap.add_argument("--data-dir", default=Path("data"), type=Path)
    ap.add_argument("--day", default="2026-12-25")
    ap.add_argument("--delhaize-day", default="2026-12-20")
    a = ap.parse_args()

    sources = [("colruyt/colruyt_enriched.json", "colruyt/wrong.json", "colruyt"),
               ("lidlaldi/la_enriched.json", "lidlaldi/wrong.json", None),
               ("ahcf/ah_enriched.json", "ahcf/ah_wrong.json", "ah"),
               ("ahcf/cf_enriched.json", "ahcf/cf_wrong.json", "carrefour")]
    listings, matches, overrides = [], [], []
    for data, wrong_file, store in sources:
        wrong = set(json.loads((a.seed / wrong_file).read_text(encoding="utf-8")))
        for row in json.loads((a.seed / data).read_text(encoding="utf-8")):
            listing, match = from_store_enriched(row, store, wrong)
            if problems := validate_listing(listing):
                print(f"skip {listing.get('store')}/{listing.get('sku')}: {problems}")
                continue
            if str(row["p"]["technicalArticleNumber"]) in wrong:
                overrides.append(override_for(listing))
            if listing["store"] in ("aldi", "lidl"):
                if match:
                    match.pop("listing_hash")  # live listing decides; a missing hash counts as current
                    matches.append(match)
                continue
            listings.append(listing)
            if match:
                matches.append(match)

    delhaize = from_delhaize_xlsx(a.delhaize_xlsx)
    _write(a.data_dir / "listings", a.delhaize_day, [lst for lst, _ in delhaize])
    _write(a.data_dir / "matches", a.delhaize_day, [m for _, m in delhaize if m])
    _write(a.data_dir / "listings", a.day, listings)
    _write(a.data_dir / "matches", a.day, matches)

    path = a.data_dir / "overrides.jsonl"
    existing = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
    merged = {(o["store"], o["sku"]): o for o in existing + overrides}
    path.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in merged.values()), encoding="utf-8")

    counts: dict[str, int] = {}
    for lst in listings + [lst for lst, _ in delhaize]:
        counts[lst["store"]] = counts.get(lst["store"], 0) + 1
    print(json.dumps({"listings": counts, "matches": len(matches) + sum(1 for _, m in delhaize if m),
                      "overrides": len(merged)}, indent=1))


if __name__ == "__main__":
    main()
