"""App context: rutracker client + SQLite cache."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from .cache import SQLiteCache
from .clients.browser import PlaywrightRutrackerClient
from .clients.index import VideoIndex
from .clients.rutracker import RutrackerClient
from .config import Settings


class RutrackerClientProtocol(Protocol):
    async def open(self) -> None: ...

    async def aclose(self) -> None: ...

    async def search(
        self, query: str, *, category: int | None = None, limit: int = 10
    ) -> list[dict[str, Any]]: ...

    async def download_torrent(self, topic_id: int) -> tuple[str, bytes]: ...

    async def magnet_link(self, topic_id: int) -> str | None: ...

    async def topic_info(self, topic_id: int) -> dict[str, Any] | None: ...


@dataclass
class AppContext:
    settings: Settings
    cache: SQLiteCache
    rutracker: RutrackerClientProtocol
    index: VideoIndex | None = None


@asynccontextmanager
async def build_app_context(settings: Settings) -> AsyncIterator[AppContext]:
    cache = SQLiteCache(settings.cache_path)
    await cache.open()
    client: RutrackerClientProtocol
    if settings.rutracker_backend in {"playwright", "firefox"}:
        client = PlaywrightRutrackerClient(
            base_url=settings.rutracker_base_url,
            firefox_profile=(
                settings.rutracker_firefox_profile
                if settings.rutracker_backend == "firefox"
                else None
            ),
            cdp_url=settings.rutracker_browser_cdp_url,
            connect_timeout=settings.rutracker_browser_connect_timeout_seconds,
            connect_attempts=settings.rutracker_browser_connect_attempts,
            connect_backoff=settings.rutracker_browser_connect_backoff_seconds,
            profile_dir=settings.rutracker_browser_profile,
            executable_path=settings.rutracker_browser_executable_path,
            browser_proxy=settings.rutracker_browser_proxy_url,
            idle_timeout=settings.rutracker_browser_idle_timeout_seconds,
            manual_login_grace=settings.rutracker_browser_manual_login_grace_seconds,
            login=settings.rutracker_login,
            password=settings.rutracker_password,
        )
    else:
        client = RutrackerClient(
            login=settings.rutracker_login,
            password=settings.rutracker_password,
            base_url=settings.rutracker_base_url,
            cookies_path=settings.rutracker_cookies_path,
            proxy_url=settings.rutracker_proxy_url,
        )
    index = None
    if settings.rutracker_index_urls:
        index = VideoIndex(
            settings.rutracker_index_urls,
            cache,
            settings.cache_ttl_search_seconds,
            fallback=settings.rutracker_fallback_index_url,
        )
    # Browsers start lazily, so MCP startup does not depend on the display.
    await client.open()
    try:
        yield AppContext(settings=settings, cache=cache, rutracker=client, index=index)
    finally:
        await client.aclose()
        await cache.close()
