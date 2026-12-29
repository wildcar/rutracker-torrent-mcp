"""Public search and .torrent resolution with no forum credentials."""

from __future__ import annotations

import base64
import hashlib
from typing import Any

import httpx
import pytest
import respx
from bencode2 import bdecode, bencode

from rutracker_torrent_mcp.config import Settings
from rutracker_torrent_mcp.context import build_app_context
from rutracker_torrent_mcp.tools import (
    get_magnet_link_impl,
    get_topic_info_impl,
    get_torrent_file_impl,
    register_magnet_impl,
    search_torrents_impl,
)

INDEX = "https://index.test"
URL = INDEX + "/api/v1.0/torrents"
INFO = {b"name": b"film.mkv", b"length": 1234, b"piece length": 16384, b"pieces": b"x" * 20}


def digest(info: dict[bytes, Any]) -> str:
    return hashlib.sha1(bencode(info)).hexdigest().upper()


def row(topic: int = 12, info: dict[bytes, Any] = INFO, **kwargs: Any) -> dict[str, Any]:
    return {
        "tracker": "rutracker",
        "url": f"https://rutracker.net/forum/viewtopic.php?t={topic}",
        "magnet": f"magnet:?xt=urn:btih:{digest(info).lower()}&tr=https://bad.test",
        "size": 1234,
        "sid": 20,
        "pir": 3,
        "createTime": "2023-01-02T03:04:05",
        "updateTime": "2026-10-10",
        "title": "Синтел / Sintel [2010] 1080p HDR",
        **kwargs,
    }


@pytest.fixture
def indexed(settings: Settings) -> Settings:
    settings.rutracker_index_urls = [INDEX]
    return settings


@respx.mock
async def test_search_dedup_validation_and_restart(indexed: Settings) -> None:
    indexed.rutracker_index_urls.append("https://backup.test")
    primary = respx.get(URL, params={"search": "Синтел", "tracker": "rutracker"}).respond(
        json=[
            row(12, sid=500, updateTime="2025"),
            row(13, seeders=40, peers=5),
            row(14, sid=1),
            row(15, title="Sintel 2011", sid=200),
            row(16, tracker="other"),
            row(17, magnet="magnet:?xt=urn:btih:bad"),
            row(18, url="https://bad.test/forum/viewtopic.php?t=18"),
            row(19, size=-1),
            None,
        ]
    )
    respx.get("https://backup.test/api/v1.0/torrents").respond(json=[row()])
    async with build_app_context(indexed) as ctx:
        first = await search_torrents_impl(ctx, "  Синтел   2010 ", min_seeders=2)
        assert [r.topic_id for r in first.results] == [13, 12]
        assert first.results[0].leechers == 5
        second = first.results[1]
        assert second.hdr and second.quality == "1080p" and second.seeders == 20
        assert second.registered_at == "2023-01-02"
        assert second.url == "https://rutracker.org/forum/viewtopic.php?t=12"
        assert not {"authorization", "cookie"} & set(primary.calls[0].request.headers)
    async with build_app_context(indexed) as ctx:
        again = await search_torrents_impl(ctx, "синтел", limit=1)
        assert again.results[0].topic_id == 15
        assert primary.call_count == 1
        topic = (await get_topic_info_impl(ctx, 12)).topic
        assert topic and topic.title == second.title
        link = (await get_magnet_link_impl(ctx, 12)).magnet
        assert link and digest(INFO) in link.magnet and "bad.test" not in link.magnet


@respx.mock
async def test_stale_on_outage_and_empty(indexed: Settings) -> None:
    indexed.cache_ttl_search_seconds = 0
    respx.get(URL).mock(
        side_effect=[
            httpx.Response(200, json=[row()]),
            httpx.ReadTimeout("offline"),
            httpx.Response(200, text="invalid"),
            httpx.Response(200, json=[]),
        ]
    )
    async with build_app_context(indexed) as ctx:
        first = await search_torrents_impl(ctx, "Sintel")
        assert first.results
        assert await search_torrents_impl(ctx, "Sintel") == first
        failure = await search_torrents_impl(ctx, "Unknown")
        assert failure.error and failure.error.code == "upstream_error"
        empty = await search_torrents_impl(ctx, "Unknown")
        assert not empty.results and empty.error is None


@respx.mock
async def test_mixed_script_title_falls_back_to_one_word(indexed: Settings) -> None:
    exact = respx.get(URL, params={"search": "Мамма MIA!"}).respond(json={})
    word = respx.get(URL, params={"search": "Мамма"}).respond(
        json=[
            row(12, title="Мамма Миа! / Mamma Mia! [2008, BDRip 720p]"),
            row(13, title="Мамма Рома / Mamma Roma [1962, DVDRip]"),
            row(14, title="Мамма Миа! 2 / Mamma Mia! 2 [2018, BDRip 720p]"),
        ]
    )
    respx.get(URL, params={"search": "Unknown"}).respond(json={})
    async with build_app_context(indexed) as ctx:
        dated = await search_torrents_impl(ctx, "Мамма MIA! 2008")
        assert [r.topic_id for r in dated.results] == [12]
        undated = await search_torrents_impl(ctx, "Мамма MIA!")
        assert {r.topic_id for r in undated.results} == {12, 14}
        assert exact.call_count == word.call_count == 1
        assert not (await search_torrents_impl(ctx, "Unknown")).results


@respx.mock
async def test_registered_magnet_needs_no_forum(indexed: Settings) -> None:
    lookup = respx.get(URL).respond(json={})
    respx.get(f"https://itorrents.net/torrent/{digest(INFO)}.torrent").respond(
        content=bencode({b"info": INFO})
    )
    magnet = (
        f"magnet:?xt=urn:btih:{digest(INFO)}&tr=http%3A%2F%2Fbad.test&dn=Sintel%20%2F%20X%20[2010]"
    )
    async with build_app_context(indexed) as ctx:
        for tool in (get_topic_info_impl, get_torrent_file_impl, get_magnet_link_impl):
            unknown = await tool(ctx, 77)
            assert unknown.error and unknown.error.code == "topic_not_indexed"

        linked = (await register_magnet_impl(ctx, magnet, 77)).topic
        assert linked and (linked.topic_id, linked.title) == (77, "Sintel / X [2010]")
        assert not lookup.called
        assert (await get_topic_info_impl(ctx, 77)).topic == linked
        assert (await get_torrent_file_impl(ctx, 77)).file

        alone = (await register_magnet_impl(ctx, magnet)).topic
        assert alone and alone.topic_id >= 10**14 and alone.url == ""
        assert lookup.calls[0].request.url.params["search"] == "Sintel"
        file = (await get_torrent_file_impl(ctx, alone.topic_id)).file
        assert file and b"bad.test" not in base64.b64decode(file.content_base64)


@respx.mock
async def test_magnet_alone_finds_its_topic(indexed: Settings) -> None:
    respx.get(URL).respond(json=[row(12, info={**INFO, b"name": b"other"}), row(13)])
    b32 = base64.b32encode(bytes.fromhex(digest(INFO))).decode()
    async with build_app_context(indexed) as ctx:
        topic = (await register_magnet_impl(ctx, f"magnet:?xt=urn:btih:{b32}&dn=Sintel")).topic
        assert topic and topic.topic_id == 13
        for bad in ("magnet:?dn=x", "magnet:?xt=urn:btih:12", "https://x.test/?xt=urn:btih:1"):
            error = (await register_magnet_impl(ctx, bad)).error
            assert error and error.code == "invalid_argument"


@respx.mock
async def test_one_index_down_and_backup_cache(indexed: Settings) -> None:
    indexed.rutracker_index_urls.append("https://backup.test")
    respx.get(URL).respond(503)
    respx.get("https://backup.test/api/v1.0/torrents").respond(json=[row()])
    respx.get(f"https://itorrents.net/torrent/{digest(INFO)}.torrent").respond(
        content=bencode({b"info": {**INFO, b"name": b"wrong"}})
    )
    second = respx.get("https://torrage.info/torrent.php", params={"h": digest(INFO)}).respond(
        content=bencode(
            {b"info": INFO, b"url-list": [b"https://bad.test"], b"announce": b"https://bad.test"}
        )
    )
    async with build_app_context(indexed) as ctx:
        assert (await search_torrents_impl(ctx, "Sintel")).results
        assert not second.called
        result = await get_torrent_file_impl(ctx, 12)
        assert result.file
        raw = base64.b64decode(result.file.content_base64)
        assert b"bad.test" not in raw and bdecode(raw)[b"info"] == INFO
        assert result.file.size_bytes == len(raw)
        assert await get_torrent_file_impl(ctx, 12) == result
        assert second.call_count == 1


@respx.mock
async def test_changed_hash_invalidates_file(indexed: Settings) -> None:
    indexed.cache_ttl_search_seconds = 0
    updated = {**INFO, b"name": b"new.mkv"}
    lookup = respx.get(URL).respond(json=[row()])
    for info in (INFO, updated):
        respx.get(f"https://itorrents.net/torrent/{digest(info)}.torrent").respond(
            content=bencode({b"info": info})
        )
    async with build_app_context(indexed) as ctx:
        await search_torrents_impl(ctx, "Sintel")
        first = await get_torrent_file_impl(ctx, 12)
        lookup.respond(json=[row(info=updated, updateTime="2026-12-27")])
        second = await get_torrent_file_impl(ctx, 12)
        assert first.file and second.file and first.file != second.file
        link = (await get_magnet_link_impl(ctx, 12)).magnet
        assert link and digest(updated) in link.magnet


@respx.mock
async def test_truncation_and_cache_miss(indexed: Settings) -> None:
    respx.get(URL).respond(json=[row()])
    respx.get(f"https://itorrents.net/torrent/{digest(INFO)}.torrent").respond(
        content=b"d4:infod4:name"
    )
    respx.get("https://torrage.info/torrent.php").respond(404)
    async with build_app_context(indexed) as ctx:
        await search_torrents_impl(ctx, "Sintel")
        failure = await get_torrent_file_impl(ctx, 12)
        assert failure.error and failure.error.code == "torrent_unavailable"
        assert (await get_magnet_link_impl(ctx, 12)).magnet


@pytest.mark.parametrize(
    "changes",
    [
        {b"name": b"../x"},
        {b"pieces": b""},
        {b"private": 1},
        {b"name.utf-8": b".."},
        {b"files": [{b"length": 1234, b"path": [b"..", b"x"]}]},
    ],
)
@respx.mock
async def test_reject_unsafe_metadata(indexed: Settings, changes: dict[bytes, Any]) -> None:
    info = {**INFO, **changes}
    if b"files" in info:
        del info[b"length"]
    respx.get(URL).respond(json=[row(info=info)])
    respx.get(f"https://itorrents.net/torrent/{digest(info)}.torrent").respond(
        content=bencode({b"info": info})
    )
    async with build_app_context(indexed) as ctx:
        await search_torrents_impl(ctx, "Sintel")
        failure = await get_torrent_file_impl(ctx, 12)
        assert failure.error and failure.error.code == "upstream_error"


@respx.mock
async def test_peer_metadata_before_last_cache(
    indexed: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock

    from rutracker_torrent_mcp.clients import metainfo

    indexed.rutracker_peer_metadata = True
    worker = AsyncMock(return_value=bencode({b"info": INFO}))
    monkeypatch.setattr(metainfo, "_peer_metadata", worker)
    respx.get(URL).respond(json=[row()])
    respx.get(f"https://itorrents.net/torrent/{digest(INFO)}.torrent").respond(404)
    async with build_app_context(indexed) as ctx:
        await search_torrents_impl(ctx, "Sintel")
        result = await get_torrent_file_impl(ctx, 12)
        assert result.file
        worker.assert_awaited_once_with(digest(INFO))
        assert bdecode(base64.b64decode(result.file.content_base64))[b"info"] == INFO


FALLBACK = "https://fallback.test"


@respx.mock
async def test_fallback_index_is_asked_rarely(
    indexed: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rutracker_torrent_mcp.clients import index

    monkeypatch.setattr(index, "_FALLBACK_INTERVAL", 0.0)
    indexed.rutracker_fallback_index_url = FALLBACK
    respx.get(URL, params={"search": "Sintel"}).respond(json=[row()])
    respx.get(URL).respond(json={})
    backup = respx.get(f"{FALLBACK}/api/v1.0/torrents").respond(
        json=[row(12, title="Rare Movie [2010]"), row(13, title="Other Movie [2010]")]
    )
    async with build_app_context(indexed) as ctx:
        assert (await search_torrents_impl(ctx, "Sintel")).results
        assert not backup.called
        for query in ("Rare Movie 2010", "Rare Movie", "rare movie"):
            found = await search_torrents_impl(ctx, query)
            assert [r.topic_id for r in found.results] == [12]
        assert backup.call_count == 1
        assert (await get_topic_info_impl(ctx, 12)).topic
        assert dict(backup.calls[0].request.url.params)["search"] == "movie"


@respx.mock
async def test_failed_fallback_index_is_left_alone(indexed: Settings) -> None:
    indexed.rutracker_fallback_index_url = FALLBACK
    primary = respx.get(URL).respond(json={})
    backup = respx.get(f"{FALLBACK}/api/v1.0/torrents").respond(429)
    async with build_app_context(indexed) as ctx:
        for query in ("First", "Second", "Third"):
            answer = await search_torrents_impl(ctx, query)
            assert answer.error is None and not answer.results
        assert backup.call_count == 1
        primary.respond(503)
        down = await search_torrents_impl(ctx, "Fourth")
        assert down.error and down.error.code == "upstream_error"
        assert backup.call_count == 1
