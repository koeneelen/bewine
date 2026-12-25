from bewine.ratings import vivino


def test_algolia_config_needs_no_page_scrape(monkeypatch):
    vivino.discover_algolia_config.cache_clear()
    monkeypatch.delenv("VIVINO_ALGOLIA_APP_ID", raising=False)
    monkeypatch.setattr(vivino, "_http_get_text", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no scrape")))
    assert vivino.discover_algolia_config() == ("9TAKGWJUXL", "60c11b2f1068885161d95ca068d3a6ae", "WINES_prod")
    vivino.discover_algolia_config.cache_clear()


def test_user_agent_is_honest():
    assert vivino.USER_AGENT.startswith("bewine/")
