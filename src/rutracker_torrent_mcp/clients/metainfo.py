"""Rebuild a minimal v1 torrent from verified public cache metadata."""

from __future__ import annotations

import asyncio
import hashlib
import sys
from typing import Any

import httpx
import structlog
from bencode2 import bdecode, bencode

from .index import ANNOUNCE, BACKUP, Release, fetch
from .rutracker import RutrackerError

log = structlog.get_logger()
_CACHES = {
    "itorrents": "https://itorrents.net/torrent/{}.torrent",
    "torrage": "https://torrage.info/torrent.php?h={}",
}


class TorrentUnavailable(RutrackerError):
    """The indexed magnet remains available."""


def _check_path(parts: object) -> None:
    if not isinstance(parts, list) or not parts:
        raise RutrackerError("Missing torrent path.")
    for part in parts:
        if (
            not isinstance(part, bytes)
            or part.strip() in (b"", b".", b"..")
            or any(c in part for c in (b"/", b"\\", b"\0"))
        ):
            raise RutrackerError("Unsafe torrent path.")


def _length(entry: dict[bytes, Any]) -> int:
    length = entry.get(b"length")
    if not isinstance(length, int) or length < 0 or b"symlink path" in entry:
        raise RutrackerError("Invalid torrent file.")
    return length


def _validate(info: dict[bytes, Any]) -> None:
    if info.get(b"private") or b"meta version" in info:
        raise RutrackerError("Expected a public v1 torrent.")
    _check_path([info.get(b"name")])
    if b"name.utf-8" in info:
        _check_path([info[b"name.utf-8"]])
    if b"files" in info:
        files = info[b"files"]
        if not isinstance(files, list) or b"length" in info:
            raise RutrackerError("Invalid torrent files.")
        total = 0
        for entry in files:
            if not isinstance(entry, dict):
                raise RutrackerError("Invalid torrent file.")
            _check_path(entry.get(b"path"))
            if b"path.utf-8" in entry:
                _check_path(entry[b"path.utf-8"])
            total += _length(entry)
    else:
        total = _length(info)
    size = info.get(b"piece length")
    pieces = info.get(b"pieces")
    if (
        not isinstance(size, int)
        or size <= 0
        or not total
        or not isinstance(pieces, bytes)
        or len(pieces) != 20 * ((total + size - 1) // size)
    ):
        raise RutrackerError("Invalid torrent pieces.")


def verified_torrent(body: bytes, release: Release) -> bytes:
    data = bdecode(body)
    if not isinstance(data, dict) or not isinstance(info := data.get(b"info"), dict):
        raise ValueError("Missing info dictionary.")
    # Hash exactly the canonical bytes emitted below. Discard all untrusted
    # outer fields, including web seeds, announce URLs and client resume data.
    if hashlib.sha1(bencode(info)).hexdigest().upper() != release.info_hash:
        raise ValueError("Wrong torrent hash.")
    _validate(info)
    return bencode(
        {
            b"announce": ANNOUNCE.encode(),
            b"announce-list": [[ANNOUNCE.encode()], [BACKUP.encode()]],
            b"comment": release.row.url.encode(),
            b"info": info,
        }
    )


_slots = asyncio.Semaphore(3)


async def _peer_metadata(info_hash: str) -> bytes:
    # Bound native worker lifetime even if a tracker or shutdown hangs.
    async with asyncio.timeout(21), _slots:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-m",
            "rutracker_torrent_mcp.clients.peer_metadata",
            info_hash,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={},
        )
        try:
            body, _ = await process.communicate()
            if process.returncode:
                raise ValueError("Metadata worker failed")
            return body
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


async def download(release: Release, *, peers: bool) -> tuple[str, bytes]:
    sources = ["itorrents", "peers", "torrage"] if peers else ["itorrents", "torrage"]
    for source in sources:
        try:
            if source == "peers":
                body = await _peer_metadata(release.info_hash)
            else:
                body = await fetch(_CACHES[source].format(release.info_hash))
            content = verified_torrent(body, release)
        except (ValueError, OSError, RecursionError, OverflowError, httpx.HTTPError) as exc:
            log.warning(
                "index.cache_miss",
                source=source,
                topic=release.row.topic_id,
                error=type(exc).__name__,
            )
            continue
        log.info("index.file", source=source, topic=release.row.topic_id)
        return f"[rutracker.org].t{release.row.topic_id}.torrent", content
    raise TorrentUnavailable("Torrent metadata unavailable. Try the indexed magnet.")
