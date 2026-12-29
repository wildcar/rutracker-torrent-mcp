"""MCP tool implementations.

Five tools:

- ``search_torrents(query, category=None, min_seeders=0, limit=10)``
- ``get_torrent_file(topic_id)`` — returns the .torrent bytes base64-encoded
- ``get_magnet_link(topic_id)``
- ``get_topic_info(topic_id)``
- ``register_magnet(magnet, topic_id=None)``

Captcha / login failures bubble up as structured :class:`ToolError` with
a stable ``code`` so the calling bot can render a specific instruction
to the operator.
"""

from __future__ import annotations

import asyncio
import base64

import structlog

from .clients import metainfo
from .clients.index import SYNTHETIC_TOPIC_BASE
from .clients.rutracker import (
    CloudflareChallenge,
    LoginCaptchaRequired,
    LoginFailed,
    ManualLoginRequired,
    NotAuthenticated,
    RutrackerError,
)
from .context import AppContext
from .models import (
    GetMagnetLinkResponse,
    GetTopicInfoResponse,
    GetTorrentFileResponse,
    MagnetLink,
    SearchTorrentsResponse,
    ToolError,
    TopicInfo,
    TorrentFile,
    TorrentSearchResult,
)
from .shared_search import shared_search

log = structlog.get_logger()


# ---------------------------------------------------------------------------
# search_torrents
# ---------------------------------------------------------------------------


async def search_torrents_impl(
    ctx: AppContext,
    query: str,
    category: int | None = None,
    min_seeders: int = 0,
    limit: int = 10,
) -> SearchTorrentsResponse:
    if not query or not query.strip():
        return SearchTorrentsResponse(
            error=ToolError(code="invalid_argument", message="`query` must not be empty.")
        )
    if limit < 1 or limit > 50:
        return SearchTorrentsResponse(
            error=ToolError(code="invalid_argument", message="`limit` must be between 1 and 50.")
        )

    path = ctx.settings.rutracker_shared_search_path
    if path is not None and category is None:
        shared = await asyncio.to_thread(shared_search, path, query, min_seeders, limit)
        if shared is not None:
            log.info("rutracker.shared_search", count=len(shared.results))
            return shared

    if ctx.index is not None and category is None:
        try:
            return await ctx.index.search(query, min_seeders, limit)
        except RutrackerError as exc:
            return SearchTorrentsResponse(error=ToolError(code="upstream_error", message=str(exc)))

    cache_args = {"q": query, "c": category, "ms": min_seeders, "l": limit}
    cache_key = ctx.cache.make_key("search_torrents", cache_args)
    if (cached := await ctx.cache.get(cache_key)) is not None:
        return SearchTorrentsResponse.model_validate(cached)

    try:
        # Ask rutracker for the top ``limit`` by seeders and filter locally
        # since the tracker has no "min seeders" query parameter.
        raw_rows = await ctx.rutracker.search(query, category=category, limit=limit * 3)
    except (
        CloudflareChallenge,
        LoginCaptchaRequired,
        LoginFailed,
        ManualLoginRequired,
        NotAuthenticated,
    ) as exc:
        return SearchTorrentsResponse(error=_auth_error(exc))
    except RutrackerError as exc:
        return SearchTorrentsResponse(
            error=ToolError(code="upstream_error", message=f"rutracker search failed: {exc}")
        )
    except Exception as exc:
        log.warning("rutracker.search_failed", error=str(exc))
        return SearchTorrentsResponse(
            error=ToolError(code="upstream_error", message=f"rutracker search failed: {exc}")
        )

    rows = [r for r in raw_rows if r["seeders"] >= min_seeders][:limit]
    results = [TorrentSearchResult(**r) for r in rows]
    response = SearchTorrentsResponse(results=results)
    await ctx.cache.set(
        cache_key, response.model_dump(mode="json"), ctx.settings.cache_ttl_search_seconds
    )
    return response


# ---------------------------------------------------------------------------
# get_torrent_file
# ---------------------------------------------------------------------------


async def get_torrent_file_impl(ctx: AppContext, topic_id: int) -> GetTorrentFileResponse:
    if topic_id <= 0:
        return GetTorrentFileResponse(
            error=ToolError(
                code="invalid_argument", message="`topic_id` must be a positive integer."
            )
        )

    release = await ctx.index.topic(topic_id, refresh=True) if ctx.index else None
    cache_key = ctx.cache.make_key("get_torrent_file", {"t": topic_id})
    if release:
        cache_key += ":" + release.info_hash
    if (cached := await ctx.cache.get(cache_key)) is not None:
        return GetTorrentFileResponse.model_validate(cached)
    if ctx.index is not None and release is None:
        return GetTorrentFileResponse(error=_not_indexed(topic_id))

    try:
        if release:
            filename, content = await metainfo.download(
                release, peers=ctx.settings.rutracker_peer_metadata
            )
        else:
            filename, content = await ctx.rutracker.download_torrent(topic_id)
    except metainfo.TorrentUnavailable as exc:
        return GetTorrentFileResponse(error=ToolError(code="torrent_unavailable", message=str(exc)))
    except (
        CloudflareChallenge,
        LoginCaptchaRequired,
        LoginFailed,
        ManualLoginRequired,
        NotAuthenticated,
    ) as exc:
        return GetTorrentFileResponse(error=_auth_error(exc))
    except RutrackerError as exc:
        return GetTorrentFileResponse(
            error=ToolError(code="upstream_error", message=f"rutracker download failed: {exc}")
        )

    payload = TorrentFile(
        topic_id=topic_id,
        filename=filename,
        content_base64=base64.b64encode(content).decode("ascii"),
        size_bytes=len(content),
    )
    response = GetTorrentFileResponse(file=payload)
    await ctx.cache.set(
        cache_key, response.model_dump(mode="json"), ctx.settings.cache_ttl_torrent_seconds
    )
    return response


# ---------------------------------------------------------------------------
# get_magnet_link
# ---------------------------------------------------------------------------


async def get_magnet_link_impl(ctx: AppContext, topic_id: int) -> GetMagnetLinkResponse:
    if topic_id <= 0:
        return GetMagnetLinkResponse(
            error=ToolError(
                code="invalid_argument", message="`topic_id` must be a positive integer."
            )
        )

    release = await ctx.index.topic(topic_id) if ctx.index else None
    if release:
        return GetMagnetLinkResponse(magnet=MagnetLink(topic_id=topic_id, magnet=release.magnet))

    cache_key = ctx.cache.make_key("get_magnet_link", {"t": topic_id})
    if (cached := await ctx.cache.get(cache_key)) is not None:
        return GetMagnetLinkResponse.model_validate(cached)
    if ctx.index is not None and release is None:
        return GetMagnetLinkResponse(error=_not_indexed(topic_id))

    try:
        magnet = await ctx.rutracker.magnet_link(topic_id)
    except (
        CloudflareChallenge,
        LoginCaptchaRequired,
        LoginFailed,
        ManualLoginRequired,
        NotAuthenticated,
    ) as exc:
        return GetMagnetLinkResponse(error=_auth_error(exc))
    except RutrackerError as exc:
        return GetMagnetLinkResponse(
            error=ToolError(code="upstream_error", message=f"rutracker topic fetch failed: {exc}")
        )

    if not magnet:
        return GetMagnetLinkResponse(
            error=ToolError(code="not_found", message=f"No magnet link on topic {topic_id}.")
        )

    response = GetMagnetLinkResponse(magnet=MagnetLink(topic_id=topic_id, magnet=magnet))
    await ctx.cache.set(
        cache_key, response.model_dump(mode="json"), ctx.settings.cache_ttl_torrent_seconds
    )
    return response


# ---------------------------------------------------------------------------
# get_topic_info
# ---------------------------------------------------------------------------


async def get_topic_info_impl(ctx: AppContext, topic_id: int) -> GetTopicInfoResponse:
    if topic_id <= 0:
        return GetTopicInfoResponse(
            error=ToolError(
                code="invalid_argument", message="`topic_id` must be a positive integer."
            )
        )

    release = await ctx.index.topic(topic_id) if ctx.index else None
    if release:
        return GetTopicInfoResponse(
            topic=TopicInfo.model_validate(release.row, from_attributes=True)
        )

    cache_key = ctx.cache.make_key("get_topic_info", {"t": topic_id})
    if (cached := await ctx.cache.get(cache_key)) is not None:
        return GetTopicInfoResponse.model_validate(cached)
    if ctx.index is not None and release is None:
        return GetTopicInfoResponse(error=_not_indexed(topic_id))

    try:
        raw = await ctx.rutracker.topic_info(topic_id)
    except (
        CloudflareChallenge,
        LoginCaptchaRequired,
        LoginFailed,
        ManualLoginRequired,
        NotAuthenticated,
    ) as exc:
        return GetTopicInfoResponse(error=_auth_error(exc))
    except RutrackerError as exc:
        return GetTopicInfoResponse(
            error=ToolError(code="upstream_error", message=f"rutracker topic fetch failed: {exc}")
        )

    if raw is None:
        return GetTopicInfoResponse(
            error=ToolError(
                code="not_found",
                message=f"No parseable title on topic {topic_id} (removed or restricted?).",
            )
        )

    response = GetTopicInfoResponse(topic=TopicInfo(**raw))
    # Topic title rarely changes; reuse the search-cache TTL bucket so we
    # don't hammer rutracker on retries.
    await ctx.cache.set(
        cache_key, response.model_dump(mode="json"), ctx.settings.cache_ttl_search_seconds
    )
    return response


# ---------------------------------------------------------------------------
# register_magnet
# ---------------------------------------------------------------------------


async def register_magnet_impl(
    ctx: AppContext, magnet: str, topic_id: int | None = None
) -> GetTopicInfoResponse:
    if ctx.index is None:
        return GetTopicInfoResponse(
            error=ToolError(code="not_configured", message="RUTRACKER_INDEX_URLS is empty.")
        )
    if topic_id is not None and not 0 < topic_id < SYNTHETIC_TOPIC_BASE:
        return GetTopicInfoResponse(
            error=ToolError(code="invalid_argument", message="`topic_id` is out of range.")
        )
    try:
        release = await ctx.index.register(magnet, topic_id)
    except ValueError as exc:
        return GetTopicInfoResponse(error=ToolError(code="invalid_argument", message=str(exc)))
    return GetTopicInfoResponse(topic=TopicInfo.model_validate(release.row, from_attributes=True))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _not_indexed(topic_id: int) -> ToolError:
    """Indexed deployments never open the forum for a topic: it answers with
    an endless Cloudflare challenge."""
    return ToolError(
        code="topic_not_indexed",
        message=f"Topic {topic_id} is not known yet. Search by title or register its magnet link.",
    )


def _auth_error(exc: Exception) -> ToolError:
    """Translate an authentication-path exception into a stable tool error."""
    if isinstance(exc, CloudflareChallenge):
        return ToolError(
            code="cloudflare_challenge",
            message=(
                "rutracker is behind an interactive Cloudflare challenge. The login "
                "session is likely still valid — open the challenge link (or noVNC) "
                "and complete the verification in the browser."
            ),
        )
    if isinstance(exc, ManualLoginRequired):
        return ToolError(
            code="manual_auth_required",
            message=(
                "rutracker browser session is logged out. Open the challenge link "
                "(or noVNC) and sign in."
            ),
        )
    if isinstance(exc, LoginCaptchaRequired):
        return ToolError(
            code="captcha_required",
            message=(
                "rutracker is requesting a captcha. Sign in manually in the active browser. "
                "For curl, update the cookie jar (RUTRACKER_COOKIES_PATH)."
            ),
        )
    if isinstance(exc, NotAuthenticated):
        return ToolError(
            code="not_configured",
            message="rutracker credentials are not configured (RUTRACKER_LOGIN / RUTRACKER_PASSWORD).",
        )
    if isinstance(exc, LoginFailed):
        return ToolError(
            code="login_failed",
            message="rutracker rejected the supplied credentials.",
        )
    return ToolError(code="upstream_error", message=str(exc))


__all__ = [
    "get_magnet_link_impl",
    "get_topic_info_impl",
    "get_torrent_file_impl",
    "register_magnet_impl",
    "search_torrents_impl",
]
