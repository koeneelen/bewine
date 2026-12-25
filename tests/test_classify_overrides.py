import json
from pathlib import Path

import pytest

from bewine import classify
from bewine.delta import replay_deltas, write_daily_delta

CANDS = [
    {"id": 11, "name": "Cava Brut", "winery": "Pere de Moncada", "type_id": 3, "rating": 3.6, "ratings_count": 900},
    {"id": 12, "name": "Cava Brut Rosé", "winery": "Pere de Moncada", "type_id": 3, "rating": 3.5, "ratings_count": 500},
]


def _seed(tmp_path: Path, title="Pere de Moncada Cava Brut Rosé 75 cl", sku="1142"):
    rec = {"store": "aldi", "drink": "wine", "sku": sku, "title": title, "price_eur": 5.99, "wine_type": "sparkling"}
    write_daily_delta(tmp_path / "listings", "2026-12-25", {("aldi", "wine", sku): rec},
                      touched_scopes={("aldi", "wine")}, status_lines=[{"store": "aldi", "drink": "wine", "seen": 1}])


@pytest.fixture
def llm(monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_TOKEN", "gh-test")
    monkeypatch.delenv("BEWINE_LLM_API_KEY", raising=False)
    monkeypatch.delenv("BEWINE_LLM_URL", raising=False)
    monkeypatch.delenv("BEWINE_LLM_MODEL", raising=False)
    monkeypatch.setattr(classify.vivino, "search_batch", lambda qs, hits=8: {q: CANDS for q in qs})

    def fake(payload, *, api_url, model, api_key, **kw):
        calls.append({"payload": payload, "api_url": api_url, "model": model, "api_key": api_key})
        return [{"store": p["store"], "sku": p["sku"], "vivino_wine_id": calls[0].get("pick", 11),
                 "sellable_wine": True, "color": "sparkling", "confidence": "high", "reason": "llm"} for p in payload]

    monkeypatch.setattr(classify, "_call_openai_compat", fake)
    return calls


def _match(tmp_path):
    state, _ = replay_deltas(tmp_path / "matches")
    return state[("aldi", "wine", "1142")]


def test_override_skips_llm(tmp_path, llm):
    _seed(tmp_path)
    (tmp_path / "overrides.jsonl").write_text(
        json.dumps({"store": "aldi", "sku": "1142", "vivino_id": None, "reason": "hand-checked"}) + "\n", encoding="utf-8")
    classify.classify_pending_wines(data_dir=tmp_path, day="2026-12-25")
    m = _match(tmp_path)
    assert m.get("vivino_wine_id") is None and m["reason"] == "override"
    assert llm == []


def test_rule_violating_pick_is_unmatched(tmp_path, llm):
    _seed(tmp_path)  # rosé listing; the fake LLM picks 11, the white Cava Brut
    classify.classify_pending_wines(data_dir=tmp_path, day="2026-12-25")
    m = _match(tmp_path)
    assert m.get("vivino_wine_id") is None and "colour" in m["reason"]
    assert [c["id"] for c in llm[0]["payload"][0]["vivino_candidates"]] == [12]


def test_appellation_only_needs_high_confidence(tmp_path, llm, monkeypatch):
    _seed(tmp_path, title="Cava Brut 75 cl")
    orig = classify._call_openai_compat
    monkeypatch.setattr(classify, "_call_openai_compat",
                        lambda p, **kw: [r | {"confidence": "medium"} for r in orig(p, **kw)])
    classify.classify_pending_wines(data_dir=tmp_path, day="2026-12-25")
    m = _match(tmp_path)
    assert m.get("vivino_wine_id") is None and "appellation" in m["reason"]


def test_llm_config_defaults_to_github_models(llm):
    url, model, key = classify.llm_config()
    assert (url, model, key) == ("https://models.github.ai/inference", "openai/gpt-4.1-mini", "gh-test")
