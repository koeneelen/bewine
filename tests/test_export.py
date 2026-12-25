"""End-to-end exporter tests for Albert Wine and Beerculator."""

from __future__ import annotations

import json
from pathlib import Path

from bewine.delta import write_daily_delta
from bewine.export_wine import build_wine_site
from bewine.ratings import vivino


def test_vivino_country_and_grape_normalization() -> None:
    assert vivino.iso_country_name("fr") == "France"
    assert vivino.iso_country_name("us") == "United States"
    assert vivino.iso_country_name({"code": "it", "name": "Italy"}) == "Italy"
    hit = vivino._normalize_hit(
        {
            "id": 42,
            "name": "Reserve",
            "winery": {"name": "Domaine"},
            "region": {"name": "Alsace", "country": "fr"},
            "grapes": [13, 34],
            "statistics": {"ratings_average": 4.1, "ratings_count": 500},
        },
        grape_catalog={13: "Pinot Gris/Grigio", 34: "Pinot Gris/Grigio"},
    )
    assert hit["country"] == "France"
    assert hit["region"] == "Alsace"
    assert hit["grapes"] == ["Pinot Gris/Grigio"]
