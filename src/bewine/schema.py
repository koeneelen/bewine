"""The listing record every collector produces. `python -m bewine.schema --write` regenerates schema/listing.schema.json."""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from bewine.stores.registry import KNOWN_STORES

WINE_TYPES = ["red", "white", "rose", "sparkling", "sweet", "fortified", "other"]
PROMO_TYPES = ["multibuy", "percent", "amount", "price", "volume_price"]
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# field -> (kind, extra). kinds: str, bool, int, money (number > 0), num, date, enum
FIELDS: dict[str, tuple[str, Any]] = {
    "store": ("str", None),
    "sku": ("str", None),
    "title": ("str", None),
    "brand": ("str", None),
    "wine_type": ("enum", WINE_TYPES),
    "is_alcohol_free": ("bool", None),
    "size": ("str", None),
    "volume_ml": ("int", (1, None)),
    "price_eur": ("money", None),
    "regular_price_eur": ("money", None),
    "in_stock": ("bool", None),
    "branch_id": ("str", None),
    "branch_name": ("str", None),
    "vintage": ("int", (1900, 2100)),
    "country": ("str", None),
    "region": ("str", None),
    "grape": ("str", None),
    "abv": ("num", None),
    "image_url": ("str", None),
    "product_url": ("str", None),
    "promo_type": ("enum", PROMO_TYPES),
    "promo_label": ("str", None),
    "promo_min_qty": ("int", (1, None)),
    "effective_unit_price_eur": ("money", None),
    "promo_start": ("date", None),
    "promo_end": ("date", None),
    "promo_card_required": ("bool", None),
    "promo_counted": ("bool", None),
}
REQUIRED = ("store", "sku", "title", "price_eur")
MONEY = {k for k, (kind, _) in FIELDS.items() if kind == "money"}


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _check(name: str, v: Any) -> str | None:
    kind, extra = FIELDS[name]
    if kind == "str":
        return None if isinstance(v, str) and v.strip() else f"{name}: must be a non-empty string"
    if kind == "bool":
        return None if isinstance(v, bool) else f"{name}: must be true or false"
    if kind in ("money", "num"):
        if not _is_num(v):
            return f"{name}: must be a number"
        return f"{name}: must be > 0" if kind == "money" and v <= 0 else None
    if kind == "int":
        if not isinstance(v, int) or isinstance(v, bool):
            return f"{name}: must be a whole number"
        lo, hi = extra
        if v < lo or (hi is not None and v > hi):
            return f"{name}: must be between {lo} and {hi}" if hi else f"{name}: must be >= {lo}"
        return None
    if kind == "date":
        return None if isinstance(v, str) and _DATE.match(v) else f"{name}: must be a YYYY-MM-DD date"
    if kind == "enum":
        return None if v in extra else f"{name}: must be one of {', '.join(extra)}"
    raise AssertionError(kind)


def validate_listing(rec: dict[str, Any]) -> list[str]:
    """Problems with a record, as readable strings; empty means valid. Unknown keys are ignored."""
    problems = [f"{k}: required" for k in REQUIRED if rec.get(k) is None]
    for k, v in rec.items():
        if k in FIELDS and v is not None:
            p = _check(k, v)
            if p:
                problems.append(p)
    if isinstance(rec.get("store"), str) and rec["store"] not in KNOWN_STORES:
        problems.append(f"store: unknown store '{rec['store']}'")
    return problems


def normalize_listing(rec: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in rec.items() if k in FIELDS and v is not None}
    for k in MONEY & out.keys():
        out[k] = round(float(out[k]), 2)
    out["sku"] = str(out["sku"])
    out["drink"] = "wine"
    return out


def json_schema() -> dict[str, Any]:
    js = {"str": {"type": "string", "minLength": 1}, "bool": {"type": "boolean"}, "num": {"type": "number"},
          "money": {"type": "number", "exclusiveMinimum": 0}, "date": {"type": "string", "pattern": _DATE.pattern}}
    props: dict[str, Any] = {}
    for k, (kind, extra) in FIELDS.items():
        if kind == "int":
            props[k] = {"type": "integer", "minimum": extra[0]} | ({"maximum": extra[1]} if extra[1] else {})
        elif kind == "enum":
            props[k] = {"enum": extra}
        else:
            props[k] = js[kind]
    props["store"] = {"enum": sorted(KNOWN_STORES)}
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "bewine listing",
            "type": "object", "required": list(REQUIRED), "properties": props}


if __name__ == "__main__" and "--write" in sys.argv:
    out = Path(__file__).resolve().parents[2] / "schema" / "listing.schema.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(json_schema(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
