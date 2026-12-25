"""End-to-end headless browser tests driving the actual detail drawers and next-week legend."""

from __future__ import annotations

import functools
import http.server
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BEERCULATOR_DATA = ROOT / "sites" / "beerculator" / "data" / "beers.json"
BEWINE_DATA = ROOT / "sites" / "bewine" / "data" / "wines-supermarkets.json"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def _serve_sites() -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietHandler, directory=str(ROOT / "sites"))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    host, port = srv.server_address
    return srv, f"http://{host}:{port}"


@pytest.fixture(scope="module")
def browser_and_server():
    sync_api = pytest.importorskip("playwright.sync_api")

    srv, base_url = _serve_sites()
    try:
        with sync_api.sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception:
                try:
                    browser = p.chromium.launch(headless=True, channel="chrome")
                except Exception as exc:
                    pytest.skip(f"Headless Chromium unavailable: {exc}")
            try:
                yield browser, base_url
            finally:
                browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_bewine_detail_drawer_saves_and_removes_other_shops_independently(browser_and_server):
    browser, base_url = browser_and_server
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    fixed_wines = {
        "wines": [
            {
                "store": "ah",
                "sku": 100001,
                "vivino_wine_id": 990001,
                "title": "Faustino I Gran Reserva",
                "wine_type": "red",
                "country": "Spain",
                "main_grape": "Tempranillo",
                "volume_ml": 750,
                "is_standard_75cl": True,
                "match_status": "matched",
                "rating": 4.1,
                "ratings_count": 12000,
                "price_eur": 9.99,
                "regular_price_eur": 9.99,
            },
            {
                "store": "delhaize",
                "sku": "j-100001",
                "vivino_wine_id": 990001,
                "title": "Faustino I Gran Reserva",
                "wine_type": "red",
                "country": "Spain",
                "main_grape": "Tempranillo",
                "volume_ml": 750,
                "is_standard_75cl": True,
                "match_status": "matched",
                "rating": 4.1,
                "ratings_count": 12000,
                "price_eur": 11.49,
                "regular_price_eur": 11.49,
            },
        ]
    }

    try:
        page.clock.set_fixed_time("2026-12-04T17:59:00Z")
        page.route("**/data/wines*.json", lambda route: route.fulfill(json=fixed_wines))
        page.route("**/data/summary.json", lambda route: route.fulfill(json={}))
        page.goto(f"{base_url}/bewine/", wait_until="networkidle")
        page.locator("[data-preset-id=all]").click()
        page.wait_for_selector("#wine-tbody tr")

        # Open a multi-shop wine that has "also at" in the browse table (e.g. Faustino I Gran Reserva)
        multi_row = page.locator("#wine-tbody tr", has=page.locator(".store-also")).first
        multi_row.click()
        page.wait_for_selector("#detail-drawer:not([hidden])")
        page.wait_for_selector("#drawer-other-stores:not([hidden])")

        other_row = page.locator("#drawer-other-stores-body tr").first
        other_key = other_row.get_attribute("data-listing-key")
        assert other_key

        other_heart = other_row.locator(".heart-btn")
        main_save = page.locator("#drawer-save-btn")

        assert other_heart.get_attribute("aria-pressed") == "false"
        assert main_save.get_attribute("aria-pressed") == "false"

        # Save the other shop's listing from "Also at" -> featured Save stays unsaved
        other_heart.click()
        assert other_heart.get_attribute("aria-pressed") == "true"
        assert main_save.get_attribute("aria-pressed") == "false"
        assert page.locator("#saved-nav-count-desktop").text_content().strip() == "1 saved"

        # Save the featured shop's listing via main Save -> both are saved
        main_save.click()
        assert main_save.get_attribute("aria-pressed") == "true"
        assert other_heart.get_attribute("aria-pressed") == "true"
        assert page.locator("#saved-nav-count-desktop").text_content().strip() == "2 saved"

        # Remove the other shop on its own -> featured stays saved
        other_heart.click()
        assert other_heart.get_attribute("aria-pressed") == "false"
        assert main_save.get_attribute("aria-pressed") == "true"
        assert page.locator("#saved-nav-count-desktop").text_content().strip() == "1 saved"

        # Re-save the other shop, then remove the featured shop on its own -> other stays saved
        other_heart.click()
        assert page.locator("#saved-nav-count-desktop").text_content().strip() == "2 saved"
        main_save.click()
        assert main_save.get_attribute("aria-pressed") == "false"
        assert other_heart.get_attribute("aria-pressed") == "true"
        assert page.locator("#saved-nav-count-desktop").text_content().strip() == "1 saved"

        assert not errors, f"Unexpected page errors: {errors}"
    finally:
        context.close()
