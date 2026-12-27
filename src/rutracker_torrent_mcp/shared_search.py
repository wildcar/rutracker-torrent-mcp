"""Short-lived search results explicitly shared by the Firefox operator."""

from __future__ import annotations

import os
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .clients.rutracker import _release_hints
from .models import SearchTorrentsResponse, TorrentSearchResult

_MAX_BYTES = 256 * 1024
_TTL_SECONDS = 900


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    topic_id: int = Field(gt=0, le=2**53 - 1)
    title: str = Field(min_length=1, max_length=2048)
    forum_id: int | None = Field(default=None, gt=0)
    forum_name: str | None = Field(default=None, max_length=512)
    size_bytes: int = Field(gt=0, le=2**53 - 1)
    seeders: int = Field(ge=0)
    leechers: int = Field(default=0, ge=0)
    downloads: int = Field(default=0, ge=0)


class _Page(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=512)
    rows: list[_Row] = Field(min_length=1, max_length=50)


def _normalize(query: str) -> str:
    return " ".join(query.casefold().split())


def shared_search(
    path: Path, query: str, min_seeders: int, limit: int
) -> SearchTorrentsResponse | None:
    """A missing or invalid share must never take down the regular search."""
    try:
        with path.open("rb") as stream:
            # The native host replaces the snapshot atomically. Check the opened file.
            info = os.fstat(stream.fileno())
            if not 0 <= time.time() - info.st_mtime < _TTL_SECONDS or info.st_size > _MAX_BYTES:
                return None
            page = _Page.model_validate_json(stream.read(_MAX_BYTES + 1))
    except (OSError, ValueError):
        return None
    if _normalize(query) != _normalize(page.query):
        return None

    rows = sorted(page.rows, key=lambda row: row.seeders, reverse=True)
    results = []
    seen: set[int] = set()
    for row in rows:
        if row.seeders < min_seeders or row.topic_id in seen:
            continue
        seen.add(row.topic_id)
        results.append(
            TorrentSearchResult(
                **row.model_dump(),
                **_release_hints(row.title),
                url=f"https://rutracker.org/forum/viewtopic.php?t={row.topic_id}",
            )
        )
        if len(results) >= limit:
            break
    return SearchTorrentsResponse(results=results)
