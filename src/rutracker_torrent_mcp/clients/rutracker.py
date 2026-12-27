"""rutracker.org client.

No official API — everything is HTML scraping over a cookie session.

Why curl_cffi instead of httpx: rutracker.org sits behind a CDN/WAF that
fingerprints TLS handshakes. stock httpx (OpenSSL stack) hangs on
ReadTimeout because the CDN silently drops non-browser fingerprints;
``curl_cffi`` impersonates a real Chrome handshake and gets through.

Endpoints we hit:

- ``POST /forum/login.php``                — form login.
- ``GET  /forum/tracker.php?nm=<query>``   — search (seeders-desc fixed).
- ``GET  /forum/viewtopic.php?t=<id>``     — topic page (magnet link).
- ``GET  /forum/dl.php?t=<id>``            — download .torrent bytes.

Sessions are persisted to disk so a restart doesn't retrigger a fresh
login (rate-limited, captcha-prone). Captcha is surfaced as a structured
``LoginCaptchaRequired`` that the tool layer translates into
``ToolError(code='captcha_required', ...)``.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from curl_cffi.requests import AsyncSession
from selectolax.parser import HTMLParser, Node


class RutrackerError(Exception):
    """Base class for all rutracker-client errors."""


class LoginFailed(RutrackerError):
    """Credentials were rejected by rutracker."""


class LoginCaptchaRequired(RutrackerError):
    """rutracker asked for a captcha — we can't solve it automatically."""


class ManualLoginRequired(RutrackerError):
    """The persistent browser needs operator interaction to log in."""


class CloudflareChallenge(RutrackerError):
    """Cloudflare is serving an interactive challenge.

    Distinct from :class:`ManualLoginRequired`: the rutracker login session may
    be perfectly valid — Cloudflare is gating the request regardless. Telling the
    operator to re-authenticate here sends them after a problem that isn't there.
    """


class NotAuthenticated(RutrackerError):
    """The operation needs an authenticated session and no valid cookie
    is available."""


_SIZE_RE = re.compile(r"(\d+(?:[\.,]\d+)?)\s*(B|KB|MB|GB|TB)", re.IGNORECASE)
# For viewtopic.php whole-page parsing: only trust a size that follows
# the «Размер:» / «Size:» label. Anything else on the page is a false
# match (CSS classes, JS, layout widgets).
_SIZE_LABELED_RE = re.compile(
    r"(?:Размер|Size)\s*:?\s*(?:</[^>]+>\s*)*"
    r"(\d+(?:[\.,]\d+)?)\s*(B|KB|MB|GB|TB)\b",
    re.IGNORECASE,
)
_SIZE_MULT = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}
_RESOLUTION_RE = re.compile(r"\b(2160p|1080p|720p|480p)\b", re.IGNORECASE)
# Longer matches first so 'BDRemux' wins over 'BDRip' on UHD-Remux uploads.
_SOURCE_RE = re.compile(
    r"\b(BDRemux|BD-?Remux|BDRip|BluRay|UHDRip|UHD-BDRip|WEB-?DL|WEBRip|HDTVRip|HDRip|DVDRip)\b",
    re.IGNORECASE,
)
# Legacy combined regex — kept for the `quality` fallback when only a source
# is present (no resolution tag on older releases).
_QUALITY_RE = re.compile(r"\b(2160p|1080p|720p|480p|HDTVRip|BDRip|WEB-?DL|WEBRip)\b", re.IGNORECASE)
_HDR_RE = re.compile(r"\b(HDR|HDR10\+?|Dolby\s?Vision|DV)\b", re.IGNORECASE)
_DATE_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_DISPO_FILENAME_RE = re.compile(r"filename\*?=(?:UTF-8''|\")?([^\";]+)")


class RutrackerClient:
    """Async rutracker scraper backed by curl_cffi.

    Pass a pre-built ``AsyncSession`` to inject mocked transports in tests;
    in production the client creates its own session with Chrome 124
    impersonation.
    """

    def __init__(
        self,
        *,
        login: str | None,
        password: str | None,
        base_url: str,
        cookies_path: Path,
        proxy_url: str | None = None,
        session: Any = None,
        timeout: float = 30.0,
    ) -> None:
        self._login = login
        self._password = password
        self._base = base_url.rstrip("/")
        self._cookies_path = cookies_path
        self._proxy_url = proxy_url
        self._timeout = timeout
        self._session: Any = session
        self._owns_session = session is None
        self._login_lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    async def open(self) -> None:
        if self._session is None:
            kwargs: dict[str, Any] = {"impersonate": "chrome124", "timeout": self._timeout}
            if self._proxy_url:
                kwargs["proxy"] = self._proxy_url
            self._session = AsyncSession(**kwargs)
        self._load_cookies()

    async def aclose(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def search(
        self,
        query: str,
        *,
        category: int | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search by free text; returns up to ``limit`` raw rows.

        Sort is fixed: seeders descending (rutracker ``o=10&s=2``).
        """
        params: dict[str, Any] = {"nm": query, "o": 10, "s": 2}
        if category is not None:
            params["f"] = category

        html = await self._authed_get_html("/forum/tracker.php", params=params)
        rows = _parse_search(html, base_url=self._base)
        return rows[:limit]

    async def download_torrent(self, topic_id: int) -> tuple[str, bytes]:
        """Fetch the raw .torrent bytes for ``topic_id``."""
        resp = await self._authed_get("/forum/dl.php", params={"t": topic_id})
        ctype = (resp.headers.get("content-type") or "").lower()
        content = resp.content
        if "x-bittorrent" not in ctype and not content.startswith(b"d"):
            raise RutrackerError(
                f"dl.php for topic {topic_id} returned {ctype!r}; probably not authorised"
            )
        filename = _parse_disposition_filename(resp.headers.get("content-disposition", ""))
        if not filename:
            filename = f"[rutracker.org].t{topic_id}.torrent"
        return filename, content

    async def magnet_link(self, topic_id: int) -> str | None:
        """Extract the magnet link from the topic page."""
        html = await self._authed_get_html("/forum/viewtopic.php", params={"t": topic_id})
        tree = HTMLParser(html)
        for node in tree.css("a.magnet-link"):
            href = node.attributes.get("href")
            if href and href.startswith("magnet:"):
                return href
        m = re.search(r"(magnet:\?xt=urn:btih:[A-Za-z0-9:%&=+\-\.\w]+)", html)
        return m.group(1) if m else None

    async def topic_info(self, topic_id: int) -> dict[str, Any] | None:
        """Fetch topic metadata (title + forum + size + date) by topic id.

        Returns ``None`` when the topic page does not carry a parseable
        title — either the topic was removed or rutracker served a
        non-topic page (e.g. an error stub).
        """
        html = await self._authed_get_html("/forum/viewtopic.php", params={"t": topic_id})
        return _parse_topic(html, topic_id=topic_id, base_url=self._base)

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------
    async def ensure_session(self) -> None:
        if self._has_bb_session():
            return
        async with self._login_lock:
            if self._has_bb_session():
                return
            await self._do_login()

    async def _do_login(self) -> None:
        if not self._login or not self._password:
            raise NotAuthenticated("RUTRACKER_LOGIN / RUTRACKER_PASSWORD are not configured.")
        if self._session is None:
            raise RuntimeError("RutrackerClient.open() must be awaited before use.")
        data = {
            "login_username": self._login,
            "login_password": self._password,
            "login": "\u0412\u0445\u043e\u0434",  # "Вход" — rutracker's submit-button value
        }
        resp = await self._session.post(self._base + "/forum/login.php", data=data)
        body = resp.text
        if _looks_like_captcha(body):
            raise LoginCaptchaRequired(
                "rutracker returned a captcha on login; log in manually in a "
                "browser and drop the bb_session cookie into RUTRACKER_COOKIES_PATH."
            )
        if not self._has_bb_session():
            raise LoginFailed("rutracker rejected the credentials (no bb_session cookie set).")
        self._save_cookies()

    def _has_bb_session(self) -> bool:
        return self._bb_session_value() is not None

    def _bb_session_value(self) -> str | None:
        if self._session is None:
            return None
        for cookie in self._session.cookies.jar:
            if cookie.name == "bb_session" and cookie.value:
                return str(cookie.value)
        return None

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------
    async def _authed_get_html(self, path: str, *, params: dict[str, Any] | None = None) -> str:
        resp = await self._authed_get(path, params=params)
        return resp.text  # type: ignore[no-any-return]

    async def _authed_get(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        await self.ensure_session()
        assert self._session is not None
        url = self._base + path
        failed_cookie = self._bb_session_value()
        resp = await self._session.get(url, params=params)
        if _is_auth_failure(resp):
            # Refresh only the cookie that produced the failed response. Another
            # concurrent request may already have replaced it while we waited.
            async with self._login_lock:
                if self._bb_session_value() == failed_cookie:
                    self._session.cookies.clear()
                    await self._do_login()
            resp = await self._session.get(url, params=params)
        if resp.status_code >= 400:
            raise RutrackerError(f"rutracker {path} → HTTP {resp.status_code}")
        return resp

    # ------------------------------------------------------------------
    # Cookie persistence
    # ------------------------------------------------------------------
    def _load_cookies(self) -> None:
        if self._session is None or not self._cookies_path.is_file():
            return
        try:
            raw = json.loads(self._cookies_path.read_text())
        except (OSError, json.JSONDecodeError):
            return
        domain = _domain(self._base)
        for name, value in raw.items():
            self._session.cookies.set(name, str(value), domain=domain)

    def _save_cookies(self) -> None:
        if self._session is None:
            return
        self._cookies_path.parent.mkdir(parents=True, exist_ok=True)
        jar = {c.name: c.value for c in self._session.cookies.jar if c.value}
        tmp = self._cookies_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(jar))
        tmp.replace(self._cookies_path)


# ---------------------------------------------------------------------------
# HTML parsing
# ---------------------------------------------------------------------------


def _parse_search(html: str, *, base_url: str) -> list[dict[str, Any]]:
    tree = HTMLParser(html)
    table = tree.css_first("#tor-tbl")
    if table is None:
        return []
    out: list[dict[str, Any]] = []
    for row in table.css("tr.tCenter.hl-tr"):
        parsed = _parse_row(row, base_url=base_url)
        if parsed is not None:
            out.append(parsed)
    return out


def _parse_row(row: Node, *, base_url: str) -> dict[str, Any] | None:
    title_link = row.css_first("a.tLink")
    if title_link is None:
        return None
    href = title_link.attributes.get("href") or ""
    tid_match = re.search(r"t=(\d+)", href)
    if tid_match is None:
        return None
    topic_id = int(tid_match.group(1))
    title = _clean_text(title_link.text())

    forum_link = row.css_first("a.gen.f")
    forum_id: int | None = None
    forum_name: str | None = None
    if forum_link is not None:
        forum_name = _clean_text(forum_link.text())
        f_match = re.search(r"f=(\d+)", forum_link.attributes.get("href") or "")
        if f_match:
            forum_id = int(f_match.group(1))

    # Prefer the exact byte count in <u>; fall back to parsing the GB string.
    size_node = row.css_first("td.tor-size")
    size_bytes = 0
    if size_node is not None:
        exact = size_node.css_first("u")
        if exact is not None and exact.text().strip().isdigit():
            size_bytes = int(exact.text().strip())
        else:
            size_bytes = _parse_size(size_node.text())

    seeders = _to_int(_first_text(row, "b.seedmed"))
    leechers = _to_int(_first_text(row, "td.leechmed b"))
    downloads = _to_int(_first_text(row, "td.number-format"))

    date_node = row.css_first("td.t-data:last-child p") or row.css_first("td:last-child p")
    registered_at = _parse_date(date_node.text() if date_node else "")

    url = f"{base_url}/forum/viewtopic.php?t={topic_id}"

    return {
        "topic_id": topic_id,
        "title": title,
        "forum_id": forum_id,
        "forum_name": forum_name,
        "size_bytes": size_bytes,
        "seeders": max(seeders, 0),
        "leechers": max(leechers, 0),
        "downloads": max(downloads, 0),
        "registered_at": registered_at,
        **_release_hints(title),
        "url": url,
    }


def _release_hints(title: str) -> dict[str, Any]:
    resolution = _match_first(_RESOLUTION_RE, title)
    source = _match_first(_SOURCE_RE, title)
    # Normalise WEB-DL variants to the canonical form so the UI renders a
    # single label regardless of uploader formatting ('WEB-DL' / 'WEBDL').
    if source and source.upper().replace("-", "") == "WEBDL":
        source = "WEB-DL"
    # ``quality`` stays populated for backwards-compat: resolution when we
    # have one, otherwise fall back to the source tag.
    quality = resolution or source
    hdr = bool(_HDR_RE.search(title))

    return {
        "quality": quality,
        "source": source,
        "hdr": hdr,
    }


def _parse_topic(html: str, *, topic_id: int, base_url: str) -> dict[str, Any] | None:
    tree = HTMLParser(html)
    title_node = tree.css_first("a#topic-title") or tree.css_first("h1.maintitle a")
    if title_node is None:
        return None
    title = _clean_text(title_node.text())
    if not title:
        return None

    forum_id: int | None = None
    forum_name: str | None = None
    # Breadcrumb anchors all point at viewforum.php?f=…; the deepest (last)
    # one is the topic's own forum.
    forum_links = tree.css('a[href*="viewforum.php?f="]')
    if forum_links:
        last = forum_links[-1]
        forum_name = _clean_text(last.text()) or None
        m = re.search(r"f=(\d+)", last.attributes.get("href") or "")
        if m:
            forum_id = int(m.group(1))

    # Size: rutracker emits the exact byte count as the `title` attribute
    # of the `.size-humn` span (e.g. `<span class="size-humn"
    # title="3125789685">2.91 GB</span>`). Prefer that — a bare
    # _SIZE_RE.search() over the whole page used to match `<input size=5>`
    # and return 5 B for a 3 GB release. Fallback to a label-anchored
    # regex if the markup ever changes.
    size_bytes = 0
    size_node = tree.css_first("#tor-size-humn[title]") or tree.css_first(".size-humn[title]")
    title_attr = (size_node.attributes.get("title") or "") if size_node else ""
    if title_attr.strip().isdigit():
        size_bytes = int(title_attr)
    else:
        m = _SIZE_LABELED_RE.search(html.replace(",", "."))
        if m:
            try:
                size_bytes = int(float(m.group(1)) * _SIZE_MULT[m.group(2).lower()])
            except (KeyError, ValueError):
                size_bytes = 0

    registered_at = _parse_date(html)

    return {
        "topic_id": topic_id,
        "title": title,
        "forum_id": forum_id,
        "forum_name": forum_name,
        "size_bytes": size_bytes,
        "registered_at": registered_at,
        "url": f"{base_url}/forum/viewtopic.php?t={topic_id}",
    }


def _first_text(root: Node, selector: str) -> str:
    node = root.css_first(selector)
    return node.text() if node is not None else ""


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _to_int(s: str) -> int:
    m = re.search(r"-?\d+", (s or "").replace(" ", "").replace("\xa0", ""))
    return int(m.group(0)) if m else 0


def _parse_size(s: str) -> int:
    m = _SIZE_RE.search(s.replace(",", "."))
    if not m:
        return 0
    value = float(m.group(1))
    unit = m.group(2).lower()
    return int(value * _SIZE_MULT[unit])


def _parse_date(s: str) -> str | None:
    m = _DATE_RE.search(s)
    if not m:
        return None
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _match_first(regex: re.Pattern[str], s: str) -> str | None:
    m = regex.search(s)
    return m.group(1) if m else None


def _is_login_page(resp: Any) -> bool:
    url = str(getattr(resp, "url", ""))
    if "login.php" in url:
        return True
    body = getattr(resp, "text", "") or ""
    return 'name="login_username"' in body and 'name="login_password"' in body


def _is_auth_failure(resp: Any) -> bool:
    return getattr(resp, "status_code", 0) in {401, 403} or _is_login_page(resp)


def _looks_like_captcha(html: str) -> bool:
    lowered = html.lower()
    return "cap_sid" in lowered or 'name="cap_code"' in lowered or "captcha" in lowered


def _domain(base_url: str) -> str:
    without_scheme = base_url.split("://", 1)[-1]
    return without_scheme.split("/", 1)[0]


def _parse_disposition_filename(value: str) -> str:
    m = _DISPO_FILENAME_RE.search(value or "")
    if not m:
        return ""
    raw = m.group(1).strip('"')
    try:
        return unquote(raw)
    except Exception:
        return raw


__all__ = [
    "CloudflareChallenge",
    "LoginCaptchaRequired",
    "LoginFailed",
    "ManualLoginRequired",
    "NotAuthenticated",
    "RutrackerClient",
    "RutrackerError",
    "_parse_search",
    "_parse_size",
]
