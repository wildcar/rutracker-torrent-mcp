from __future__ import annotations

import json
import os
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from rutracker_torrent_mcp.context import AppContext
from rutracker_torrent_mcp.shared_search import shared_search
from rutracker_torrent_mcp.tools import search_torrents_impl


def _row(topic: int, seeds: int) -> dict[str, object]:
    return dict(topic_id=topic, title="Dune 2160p HDR WEB-DL", seeders=seeds, size_bytes=1234567)


@pytest.fixture
def share(tmp_path: Path) -> Path:
    path = tmp_path / "shared.json"
    page = {"query": "Дюна 2021", "rows": [_row(1, 2), _row(2, 7), _row(2, 7), _row(3, 3)]}
    path.write_text(json.dumps(page))
    return path


async def test_manual_search_precedes_cache_but_never_populates_it(
    app_ctx: AppContext, share: Path
) -> None:
    app_ctx.settings.rutracker_shared_search_path = share
    with patch.object(app_ctx.rutracker, "search", new=AsyncMock(return_value=[])) as backend:
        query = "дЮНА  2021"
        result = await search_torrents_impl(app_ctx, query, min_seeders=3, limit=3)
        assert [r.topic_id for r in result.results] == [2, 3]
        assert result.results[0].url == "https://rutracker.org/forum/viewtopic.php?t=2"
        assert result.results[0].quality == "2160p"
        assert result.results[0].hdr
        assert len((await search_torrents_impl(app_ctx, query, limit=1)).results) == 1
        assert not (await search_torrents_impl(app_ctx, query, min_seeders=9)).results
        backend.assert_not_awaited()
        await search_torrents_impl(app_ctx, query, category=7)
        await search_torrents_impl(app_ctx, "Дюна")
        assert backend.await_count == 2
        app_ctx.settings.rutracker_shared_search_path = share.with_suffix(".missing")
        await search_torrents_impl(app_ctx, query, min_seeders=3, limit=3)
        assert backend.await_count == 3


def test_expiry_and_validation(share: Path) -> None:
    for age in (901, -60):
        ts = time.time() - age
        os.utime(share, (ts, ts))
        assert shared_search(share, "Дюна 2021", 0, 10) is None
    for data in [b"oops", b"x" * 270000, b"{}", b'{"query":"a","rows":[]}']:
        share.write_bytes(data)
        assert shared_search(share, "a", 0, 10) is None
    for invalid in [{"url": "https://example.com"}, {"size_bytes": 0}, {"topic_id": -2}]:
        share.write_text(json.dumps({"query": "a", "rows": [{**_row(2, 3), **invalid}]}))
        assert shared_search(share, "a", 0, 10) is None
