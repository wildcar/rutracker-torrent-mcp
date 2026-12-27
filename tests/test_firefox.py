"""Firefox configuration, browser lifetime and an optional real-engine smoke test."""

from __future__ import annotations

import asyncio
import base64
import os
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from rutracker_torrent_mcp.clients.browser import PlaywrightRutrackerClient
from rutracker_torrent_mcp.config import Settings
from rutracker_torrent_mcp.context import build_app_context
from rutracker_torrent_mcp.tools import (
    get_magnet_link_impl,
    get_topic_info_impl,
    get_torrent_file_impl,
    search_torrents_impl,
)

from .test_browser import FakePage


@pytest.fixture
def firefox(settings: Settings, tmp_path: Path) -> Settings:
    settings.rutracker_backend = "firefox"
    settings.rutracker_firefox_profile = tmp_path / "firefox"
    settings.rutracker_browser_profile = tmp_path / "chrome"
    settings.rutracker_browser_executable_path = "/chrome-only"
    settings.rutracker_browser_proxy_url = "socks5://127.0.0.1:1080"
    settings.rutracker_browser_connect_backoff_seconds = 0
    return settings


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch, search_html: str) -> Mock:
    context = Mock(pages=[FakePage(html=search_html)], close=AsyncMock())
    pw = Mock(stop=AsyncMock())
    pw.firefox.launch_persistent_context = AsyncMock(return_value=context)
    monkeypatch.setattr(
        "playwright.async_api.async_playwright", lambda: Mock(start=AsyncMock(return_value=pw))
    )
    return pw


async def test_firefox_search_uses_own_profile_and_no_cdp(firefox: Settings, driver: Mock) -> None:
    launch = driver.firefox.launch_persistent_context
    async with build_app_context(firefox) as ctx:
        launch.assert_not_called()
        result = await search_torrents_impl(ctx, "Дюна", min_seeders=500, limit=1)
        assert result.error is None
        assert [row.topic_id for row in result.results] == [6126543]
        launch.assert_awaited_once_with(
            user_data_dir=firefox.rutracker_firefox_profile,
            headless=False,
            no_viewport=True,
            proxy={"server": firefox.rutracker_browser_proxy_url},
            timeout=10000,
        )
        driver.chromium.connect_over_cdp.assert_not_called()
        assert not firefox.rutracker_browser_profile.exists()
    launch.return_value.close.assert_awaited_once()
    driver.stop.assert_awaited_once()


async def test_firefox_challenge_keeps_window_for_retry(firefox: Settings, driver: Mock) -> None:
    firefox.rutracker_browser_idle_timeout_seconds = 0.02
    launch = driver.firefox.launch_persistent_context
    page = launch.return_value.pages[0]
    page.headers = {"cf-mitigated": "challenge"}
    async with build_app_context(firefox) as ctx:
        result = await search_torrents_impl(ctx, "Dune")
        assert result.error and result.error.code == "cloudflare_challenge"
        await asyncio.sleep(0.08)
        launch.return_value.close.assert_not_called()
        page.headers = {}
        assert (await search_torrents_impl(ctx, "Dune")).results
        launch.assert_awaited_once()
        assert len(page.urls) == 2


async def test_firefox_idle_closes_and_reopens(firefox: Settings, driver: Mock) -> None:
    firefox.rutracker_browser_idle_timeout_seconds = 0.02
    launch = driver.firefox.launch_persistent_context
    async with build_app_context(firefox) as ctx:
        await ctx.rutracker.search("Dune")
        await asyncio.sleep(0.08)
        launch.return_value.close.assert_awaited_once()
        driver.stop.assert_awaited_once()
        await ctx.rutracker.search("Dune")
        assert launch.await_count == 2


@pytest.mark.parametrize("configured", [True, False])
async def test_firefox_rejects_chrome_profile(
    firefox: Settings, driver: Mock, configured: bool
) -> None:
    if configured:
        firefox.rutracker_browser_profile = firefox.rutracker_firefox_profile
    else:
        firefox.rutracker_firefox_profile.mkdir()
        (firefox.rutracker_firefox_profile / "Local State").touch()
    async with build_app_context(firefox) as ctx:
        result = await search_torrents_impl(ctx, "Dune")
        assert result.error and result.error.code == "upstream_error"
        assert "separate profile" in result.error.message
        driver.firefox.launch_persistent_context.assert_not_called()


async def test_firefox_launch_error_is_sanitized(firefox: Settings, driver: Mock) -> None:
    launch = driver.firefox.launch_persistent_context
    launch.side_effect = OSError("sensitive launch log")
    async with build_app_context(firefox) as ctx:
        result = await search_torrents_impl(ctx, "Dune")
        assert result.error and result.error.code == "upstream_error"
        assert "Firefox" in result.error.message
        assert "sensitive" not in result.error.message
        assert launch.await_count == driver.stop.await_count == 3


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("RUN_FIREFOX_TEST") != "1", reason="requires Playwright Firefox and DISPLAY"
)
async def test_real_firefox_tools_with_fixtures(firefox: Settings, search_html: str) -> None:
    """Use a real Firefox page and intercept the request locally before it leaves the browser."""
    from playwright.async_api import Route

    firefox.rutracker_base_url = "https://tracker.invalid"
    firefox.rutracker_browser_proxy_url = None

    topic_html = (Path(__file__).parent / "fixtures/tracker_topic.html").read_text()
    torrent = b"d4:infod4:name4:testee"

    async def serve(route: Route) -> None:
        url = route.request.url
        if "/dl.php?" in url:
            await route.fulfill(content_type="application/x-bittorrent", body=torrent)
        else:
            body = topic_html if "/viewtopic.php?" in url else search_html
            await route.fulfill(content_type="text/html; charset=utf-8", body=body)

    async with build_app_context(firefox) as ctx:
        assert isinstance(ctx.rutracker, PlaywrightRutrackerClient)
        page = await ctx.rutracker._ensure_page()
        await page.route("https://tracker.invalid/forum/**", serve)
        result = await search_torrents_impl(ctx, "Дюна", min_seeders=500)
        assert result.error is None
        assert [row.topic_id for row in result.results] == [6126543]

        topic = await get_topic_info_impl(ctx, 6843582)
        assert topic.topic and topic.topic.forum_id == 187
        link = await get_magnet_link_impl(ctx, 6843582)
        assert link.magnet and link.magnet.magnet == "magnet:?xt=urn:btih:DEADBEEF"
        download = await get_torrent_file_impl(ctx, 6843582)
        assert download.file and base64.b64decode(download.file.content_base64) == torrent
