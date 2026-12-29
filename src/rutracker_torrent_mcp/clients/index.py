"""Public video indexes. Only the search text leaves the service."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import structlog
from pydantic import AliasChoices, BaseModel, Field

from ..cache import SQLiteCache
from ..models import SearchTorrentsResponse, TorrentSearchResult
from .rutracker import RutrackerError, _release_hints

log = structlog.get_logger()
_TOPIC = re.compile(
    r"https?://rutracker\.(?:org|net|nl)/forum/viewtopic\.php\?t=([1-9][0-9]{0,14})"
)
_YEAR = re.compile(r"\s+((?:19|20)\d{2})$")
_WORD = re.compile(r"\w+")
_STALE_TTL = 7 * 86400
# The fallback index stops answering a client that asks too often.
_FALLBACK_INTERVAL = 10.0
_FALLBACK_COOLDOWN = 1800.0
_FALLBACK_TTL = 6 * 3600
BACKUP = "udp://tracker.opentrackr.org:1337/announce"
ANNOUNCE = "http://bt.t-ru.org/ann?magnet"
# A magnet without a known topic still needs a numeric id for the tools.
# Real topic ids have seven digits, so this range cannot collide with them.
SYNTHETIC_TOPIC_BASE = 10**14
_MAX_MAGNET = 8192


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold().replace("ё", "е")))


def _parse_magnet(uri: str) -> tuple[str, str]:
    """``(info hash, display name)`` of a v1 magnet, ValueError otherwise."""
    if len(uri) > _MAX_MAGNET:
        raise ValueError("Magnet link is too long.")
    parts = urlsplit(uri.strip())
    query = parse_qs(parts.query)
    xt = [x for x in query.get("xt", []) if x.lower().startswith("urn:btih:")]
    if parts.scheme != "magnet" or len(xt) != 1:
        raise ValueError("Expected a magnet link with one v1 info hash.")
    digest = xt[0].split(":")[-1].upper()
    if re.fullmatch("[A-Z2-7]{32}", digest):
        digest = base64.b32decode(digest).hex().upper()
    if not re.fullmatch("[0-9A-F]{40}", digest):
        raise ValueError("Invalid info hash in the magnet link.")
    return digest, " ".join(query.get("dn", [""])[0].split())[:2048]


class Release(BaseModel):
    row: TorrentSearchResult
    info_hash: str = Field(pattern=r"^[A-F0-9]{40}$")
    updated: float
    query: str

    @property
    def magnet(self) -> str:
        return f"magnet:?xt=urn:btih:{self.info_hash}&tr={quote(ANNOUNCE, safe='')}&tr={quote(BACKUP, safe='')}"


class _Result(BaseModel):
    tracker: str
    url: str
    title: str = Field(min_length=1, max_length=2048)
    size: int = Field(gt=0, le=2**53 - 1)
    magnet: str = Field(max_length=8192)
    seeders: int = Field(default=0, ge=0, validation_alias=AliasChoices("seeders", "sid"))
    peers: int = Field(default=0, ge=0, validation_alias=AliasChoices("peers", "pir"))
    created: str = Field("", alias="createTime")
    updated: datetime | None = Field(None, alias="updateTime")

    def release(self, query: str) -> Release | None:
        match = _TOPIC.fullmatch(self.url)
        if not match or self.tracker.casefold() != "rutracker":
            return None
        uri = urlsplit(self.magnet)
        xt = parse_qs(uri.query).get("xt", [])
        if (
            uri.scheme != "magnet"
            or len(xt) != 1
            or not re.fullmatch("urn:btih:[0-9a-f]{40}", xt[0], re.I)
        ):
            return None
        topic_id = int(match[1])
        title = " ".join(self.title.split())
        if not title:
            return None
        row = TorrentSearchResult(
            topic_id=topic_id,
            title=title,
            size_bytes=self.size,
            seeders=self.seeders,
            leechers=self.peers,
            url=f"https://rutracker.org/forum/viewtopic.php?t={topic_id}",
            registered_at=date.fromisoformat(self.created[:10]).isoformat()
            if self.created
            else None,
            **_release_hints(title),
        )
        updated = self.updated
        if updated is not None and updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        return Release(
            row=row,
            info_hash=xt[0].split(":")[-1].upper(),
            updated=updated.timestamp() if updated else 0,
            query=query,
        )


def _with_all_words(rows: list[Release], title: str) -> list[Release]:
    wanted = _words(title)
    return [r for r in rows if wanted <= _words(r.row.title)]


async def fetch(url: str, params: dict[str, str] | None = None, limit: float = 7) -> bytes:
    """Bound even chunked responses. Never follow a redirect with a query."""
    async with (
        asyncio.timeout(limit),
        httpx.AsyncClient(trust_env=False, timeout=limit) as client,
    ):
        async with client.stream("GET", url, params=params) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes(65536):
                if len(body) + len(chunk) > 4 * 1024 * 1024:
                    raise ValueError("response too large")
                body.extend(chunk)
            return bytes(body)


async def _lookup(base: str, query: str, limit: float = 7) -> list[Release] | None:
    try:
        raw = await fetch(
            base + "/api/v1.0/torrents", {"search": query, "tracker": "rutracker"}, limit
        )
        data = json.loads(raw)
        if data == {}:
            return []
        if not isinstance(data, list):
            raise ValueError("expected list")
        rows = []
        for obj in data:
            try:
                release = _Result.model_validate(obj).release(query)
            except ValueError:
                continue
            if release:
                rows.append(release)
        if data and not rows:
            raise ValueError("no valid results")
        return rows
    except (TimeoutError, httpx.HTTPError, ValueError, RecursionError) as exc:
        log.warning("index.lookup_failed", host=urlsplit(base).hostname, error=type(exc).__name__)
        return None


class VideoIndex:
    def __init__(
        self, urls: list[str], cache: SQLiteCache, ttl: int, fallback: str | None = None
    ) -> None:
        self.fallback = fallback
        self._fallback_lock = asyncio.Lock()
        self._fallback_after = 0.0
        self.urls = urls
        self.cache = cache
        self.ttl = ttl

    async def topic(self, topic_id: int, *, refresh: bool = False) -> Release | None:
        item = await self.cache.get(f"index.topic:{topic_id}")
        if not item:
            return None
        release = Release.model_validate(item)
        # A registered magnet has no query to refresh by.
        if refresh and release.query:
            try:
                rows = await self._search(release.query)
            except RutrackerError:
                return release
            return next((r for r in rows if r.row.topic_id == topic_id), release)
        return release

    async def register(self, magnet: str, topic_id: int | None = None) -> Release:
        """Remember a pasted magnet so the topic tools work without the forum.

        Without a topic id, look the release up by name and match the hash.
        An unknown release gets a synthetic id derived from the hash.
        """
        info_hash, title = _parse_magnet(magnet)
        if topic_id is None:
            name = re.split(r"\s+/\s+|[\[(]", title)[0].strip()
            try:
                rows = await self._search(name) if name else []
            except RutrackerError:
                rows = []
            if found := next((r for r in rows if r.info_hash == info_hash), None):
                return found
            topic_id = SYNTHETIC_TOPIC_BASE + int(info_hash[:11], 16)
        known = await self.topic(topic_id)
        if known and known.info_hash == info_hash:
            return known
        title = title or (known.row.title if known else f"Magnet {info_hash[:8]}")
        release = Release(
            row=TorrentSearchResult(
                topic_id=topic_id,
                title=title,
                url=""
                if topic_id >= SYNTHETIC_TOPIC_BASE
                else f"https://rutracker.org/forum/viewtopic.php?t={topic_id}",
                **_release_hints(title),
            ),
            info_hash=info_hash,
            updated=time.time(),
            query="",
        )
        await self.cache.set(f"index.topic:{topic_id}", release.model_dump(), _STALE_TTL)
        return release

    async def _search(self, query: str) -> list[Release]:
        key = f"index.search:{query.casefold()}"
        previous = await self.cache.get(key)
        now = time.time()
        if previous and previous["fresh_until"] > now:
            return [Release.model_validate(item) for item in previous["rows"]]

        replies = await asyncio.gather(*(_lookup(url, query) for url in self.urls))
        by_topic: dict[int, Release] = {}
        for reply in replies:
            for release in reply or []:
                topic_id = release.row.topic_id
                if topic_id not in by_topic or release.updated > by_topic[topic_id].updated:
                    by_topic[topic_id] = release
        if not by_topic and None in replies:
            if previous and previous["rows"]:
                log.warning("index.stale_search")
                return [Release.model_validate(item) for item in previous["rows"]]
            if all(reply is None for reply in replies):
                raise RutrackerError("Video indexes unavailable.")
        rows = sorted(by_topic.values(), key=lambda r: r.row.seeders, reverse=True)
        serialized = [r.model_dump() for r in rows]
        entries = {
            f"index.topic:{r.row.topic_id}": item for r, item in zip(rows, serialized, strict=True)
        }
        entries[key] = {
            "fresh_until": now + (self.ttl if rows else min(60, self.ttl)),
            "rows": serialized,
        }
        await self.cache.set_many(entries, max(self.ttl, _STALE_TTL))
        log.info("index.search", sources=sum(r is not None for r in replies), count=len(rows))
        return rows

    async def _search_by_word(self, title: str) -> list[Release]:
        """Retry an empty search by one word and match the others locally.

        The indexes match the phrase as a whole, so a card title mixing scripts
        («Мамма MIA!») finds nothing although each release is named
        «Мамма Миа! / Mamma Mia!» and contains every word.
        """
        words = _WORD.findall(title)
        if len(words) < 2:
            return []
        return _with_all_words(await self._search(max(words, key=len)), title)

    async def _search_fallback(self, title: str) -> list[Release]:
        """Ask the fallback index once: by one word, filtered locally.

        Requests are spaced, answers (also empty ones) are kept for hours, and
        a failure silences the index for a while.
        """
        words = _WORD.findall(title)
        if not self.fallback or not words:
            return []
        word = max(words, key=len).casefold()
        key = f"index.fallback:{word}"
        async with self._fallback_lock:
            if cached := await self.cache.get(key):
                rows = [Release.model_validate(item) for item in cached["rows"]]
                return _with_all_words(rows, title)
            wait = self._fallback_after - time.monotonic()
            if wait > _FALLBACK_INTERVAL:
                return []
            await asyncio.sleep(max(0.0, wait))
            found = await _lookup(self.fallback, word, 20)
            pause = _FALLBACK_COOLDOWN if found is None else _FALLBACK_INTERVAL
            self._fallback_after = time.monotonic() + pause
            if found is None:
                return []
            log.info("index.fallback_search", count=len(found))
            found.sort(key=lambda r: r.row.seeders, reverse=True)
            await self.cache.set(key, {"rows": [r.model_dump() for r in found]}, _FALLBACK_TTL)
            matched = _with_all_words(found, title)
            await self.cache.set_many(
                {f"index.topic:{r.row.topic_id}": r.model_dump() for r in matched}, _STALE_TTL
            )
            return matched

    async def search(self, query: str, minimum: int, limit: int) -> SearchTorrentsResponse:
        query = " ".join(query.split())
        year = _YEAR.search(query)
        title = query[: year.start()] if year else query
        try:
            rows = await self._search(title) or await self._search_by_word(title)
        except RutrackerError:
            if not (rows := await self._search_fallback(title)):
                raise
        rows = rows or await self._search_fallback(title)
        results = [
            r.row for r in rows if r.row.seeders >= minimum and (not year or year[1] in r.row.title)
        ]
        return SearchTorrentsResponse(results=results[:limit])
