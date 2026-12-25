"""Helpers shared by the Belgian collectors."""

from __future__ import annotations

import html
import re
import time
import urllib.error
import urllib.request

USER_AGENT = "bewine/0.1 (+https://github.com/bewine)"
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
    return bool(re.search(r"alcoholvrij|alcohol-?free|sans alcool|(?<![\d.,])0[,.]0\s*%", title, re.I))


def get(url: str, *, timeout: int = 30, retries: int = 3) -> str:
    """GET with the honest bewine User-Agent; HTTPError 4xx is raised to the caller, other errors retried."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "nl-BE,nl;q=0.9"})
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
