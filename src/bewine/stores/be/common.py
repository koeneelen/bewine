"""Helpers shared by the Belgian collectors."""

from __future__ import annotations

import html
import json
import re
from decimal import ROUND_HALF_UP, Decimal
import time
import urllib.error
import urllib.request

USER_AGENT = "bewine/0.1 (+https://github.com/bewine)"

# A current-Chrome request signature, for the stores that refuse a plain Python client. Carrefour
# and Colruyt only sniff headers, so these alone clear them; AH also checks the TLS handshake, so
# it goes through get_json_browser (curl_cffi), which adds the matching fingerprint on top.
CHROME_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CHROME_HEADERS = {
    "User-Agent": CHROME_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "nl-BE,nl;q=0.9,en;q=0.8",
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Upgrade-Insecure-Requests": "1",
}
_UNIT = {"ml": 1, "cl": 10, "dl": 100, "l": 1000, "liter": 1000}
_VOL = re.compile(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(ml|cl|dl|liter|l)\b", re.I)


def parse_volume_ml(text: str | None) -> int | None:
    """Total volume of what's sold: '2 x 75 cl' -> 1500, '0,75 l' -> 750, 'bag-in-box 3 l' -> 3000."""
    m = _VOL.search(text or "")
    if not m:
        return None
    return round(int(m[1] or 1) * float(m[2].replace(",", ".")) * _UNIT[m[3].lower()])


def pack_count(text: str | None) -> int:
    m = _VOL.search(text or "")
    return int(m[1]) if m and m[1] else 1


def strip_tags(s: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def is_alcohol_free(title: str) -> bool:
    return bool(re.search(r"alcohol\s*-?vrij|alcohol-?free|sans alcool|(?<![\d.,])0[,.]0\s*%", title, re.I))


def get(url: str, *, headers: dict[str, str] | None = None, timeout: int = 30, retries: int = 3) -> str:
    """GET as the bewine client, or with `headers` (e.g. CHROME_HEADERS for a store that blocks it);
    HTTPError 4xx is raised to the caller, other errors retried."""
    hdr = {"User-Agent": USER_AGENT, "Accept-Language": "nl-BE,nl;q=0.9"}
    hdr.update(headers or {})
    req = urllib.request.Request(url, headers=hdr)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries - 1:
                raise
        time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def get_json(url: str, *, headers: dict[str, str] | None = None, timeout: int = 30, retries: int = 3) -> dict:
    """GET JSON with the honest bewine User-Agent plus `headers`; 4xx is raised, other errors retried."""
    hdr = {"User-Agent": USER_AGENT, "Accept": "application/json", "Accept-Language": "nl-BE,nl;q=0.9"}
    hdr.update(headers or {})
    req = urllib.request.Request(url, headers=hdr)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == retries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt == retries - 1:
                raise
        time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def get_json_browser(url: str, *, headers: dict[str, str] | None = None,
                     data: bytes | None = None, timeout: int = 30, retries: int = 3) -> dict:
    """GET/POST JSON through a real Chrome TLS fingerprint (curl_cffi), for a host that rejects
    Python's own TLS handshake (api.ah.be). POST when `data` is given; 4xx raised, 5xx retried."""
    from curl_cffi import requests as _cffi  # optional dep, imported only where a store needs it

    hdr = {"Accept": "application/json", "Accept-Language": "nl-BE,nl;q=0.9"}
    hdr.update(headers or {})
    for attempt in range(retries):
        kw = {"headers": hdr, "impersonate": "chrome", "timeout": timeout}
        if data is not None:
            kw["data"] = data
        resp = (_cffi.post if data is not None else _cffi.get)(url, **kw)
        if resp.status_code < 400:
            return resp.json()
        if resp.status_code < 500 or attempt == retries - 1:
            raise urllib.error.HTTPError(url, resp.status_code, getattr(resp, "reason", "") or "", None, None)
        time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _money(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def multibuy_deal(label: str | None) -> tuple[int, Decimal] | None:
    """(bottles to buy, share of the shelf price paid per bottle) for a multibuy label, else None.

    "1+1 gratis" -> (2, 1/2), "2 + 1 gratis" -> (3, 2/3), "2e gratis" -> (2, 1/2), "2de aan -50%" -> (2, 3/4).
    """
    low = (label or "").lower()
    if m := re.search(r"(\d+)\s*\+\s*(\d+)\s*gratis", low):
        x, y = int(m[1]), int(m[2])
        return (x + y, Decimal(x) / Decimal(x + y)) if x and y else None
    if re.search(r"\b2e?d?e\s+gratis", low):
        return 2, Decimal("0.5")
    if m := re.search(r"\b2e?d?e\s+(?:aan|à|tegen)\s+-?(\d+)\s*%", low):
        return 2, 1 - Decimal(int(m[1])) / 200
    return None


def effective_price(price_eur: float | None, promo_type: str | None, promo_min_qty: int | None,
                    promo_label: str | None) -> float | None:
    """Per-bottle price when a multibuy deal is on ('1+1 gratis' -> half price), else None."""
    deal = multibuy_deal(promo_label)
    if promo_type != "multibuy" or price_eur is None or not deal:
        return None
    return _money(Decimal(str(price_eur)) * deal[1])
