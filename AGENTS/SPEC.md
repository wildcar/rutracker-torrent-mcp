# rutracker-torrent-mcp — functional & technical specification

Source of truth for *what this server does* and *how it is built*. Cross-repo
contract lives in `../AGENTS/SPEC.md`; this document is repo-local.

## Purpose

Expose rutracker.org to the movie_handler system as MCP tools: free-text torrent
search, `.torrent` download (base64), magnet-link lookup, and lightweight topic
metadata. Free-text search uses optional video indexes or forum HTML. The separate v1 API provides lookups by
identifier. Forum requests use an authenticated cookie session. Priority 4; port 8767.

The download key the rest of the system uses is the composite `media_id`
`rt-<topic_id>` — this server only deals in raw `topic_id` (int).

## Stack

- Python ≥ 3.11, `asyncio`.
- Three selectable acquisition backends:
  - **`curl_cffi`** for ordinary cookie sessions and local development.
  - **Firefox** via Playwright's own headful persistent context, with an independent
    profile and the same four tools.
  - **Chromium via Playwright over CDP** for production sessions. It attaches to
    a running Chromium or launches one on a dedicated persistent profile.
- **`selectolax`** for HTML parsing.
- `pydantic` v2 + `pydantic-settings`; `structlog` (JSON); `aiosqlite` TTL cache.
- Tests: `pytest` + `pytest-asyncio` + `respx`, HTML fixtures; opt-in `integration`
  marker runs a local Firefox fixture with `RUN_FIREFOX_TEST=1`. CI: `ruff` → `mypy --strict` → `pytest`.

## Tools

All tools return a `…Response` Pydantic model carrying either the payload or
`error: ToolError` (`{code, message}`). They never raise across the MCP boundary.

### `search_torrents(query, category=None, min_seeders=0, limit=10) -> SearchTorrentsResponse`

Free-text search via `GET /forum/tracker.php?nm=<query>`. **Sort is fixed: seeders
descending** (rutracker `o=10&s=2`); there is no "min seeders" query param, so the
client over-fetches (`limit * 3`) and `min_seeders` is filtered **locally** before
truncating to `limit` (1–50, else `invalid_argument`). Empty `query` →
`invalid_argument`. Each `TorrentSearchResult` carries `topic_id`, `title`,
`forum_id`/`forum_name`, `size_bytes`, `seeders`, `leechers`, `downloads`,
`registered_at` (ISO date), parsed `quality` (resolution tag, falls back to source
tag for back-compat), `source` (release type — `WEB-DL`/`BDRip`/`BDRemux`/`WEBRip`),
`hdr` flag, and absolute `url`. Cached `CACHE_TTL_SEARCH_SECONDS` (1 h).

### `get_torrent_file(topic_id) -> GetTorrentFileResponse`

Downloads `.torrent` via `/forum/dl.php?t=<topic_id>`. Returns raw bytes
**base64-encoded** in `TorrentFile` with the `Content-Disposition` filename and
decoded `size_bytes`. Requires an authed session. `topic_id <= 0` →
`invalid_argument`. Cached `CACHE_TTL_TORRENT_SECONDS` (24 h).

### `get_magnet_link(topic_id) -> GetMagnetLinkResponse`

Parses the magnet link off `viewtopic.php?t=<topic_id>`. No magnet on the page →
`not_found`. Cached at the torrent TTL.

### `register_magnet(magnet, topic_id=None) -> GetTopicInfoResponse`

Indexed deployments only. Stores the hash and `dn` title of a pasted v1 magnet
for seven days, so the topic tools work without the forum. Without `topic_id`,
search by title and match the hash. No match → synthetic id from 10^14 up
(derived from the hash) and an empty `url`. Trackers in the magnet are dropped.

### `get_topic_info(topic_id) -> GetTopicInfoResponse`

Cheap title + forum context from `viewtopic.php?t=<topic_id>` **without** fetching
the `.torrent`. Used when a user pastes a rutracker URL directly (bot flow: clean
title → match against `movie-metadata-mcp`). Selectors: `a#topic-title` /
`h1.maintitle a` for the (required) title; trailing `a[href*="viewforum.php?f="]`
breadcrumb for forum id/name; best-effort size + upload date. Missing title →
`not_found`. Cached at the search TTL (titles rarely change).

## Autonomous video search

With `RUTRACKER_INDEX_URLS` configured, unscoped searches query JacRed
Native JSON endpoints over HTTPS using only the title and tracker name.
Strip a trailing release year for lookup and filter locally. When a title of
several words finds nothing, look up its longest word and keep releases whose
title contains every word (cards mix scripts: «Мамма MIA!»). Accept only
RuTracker topic URLs and v1 info hashes. Deduplicate topics by update date.
`RUTRACKER_FALLBACK_INDEX_URL` is asked only when the indexes find nothing or
are down: one request by the longest word, at least 10 s apart, answers kept
for 6 h, 30 min of silence after a failure.
Seed counts are snapshots. Missing forum metadata remains unset.
An unsuccessful refresh may reuse a previous result for up to seven days.
Keep the topic metadata and hash in SQLite across restarts. An indexed
topic supplies get_topic_info and a canonical magnet without forum access.
The explicit manual share is a legacy override. Unknown topics return
`topic_not_indexed` and never open the forum. Scoped searches and deployments
without indexes keep the authenticated backend.

Fetch indexed .torrent files only on request, from HTTPS metadata caches
and optionally peers via BEP 9. Use a short-lived worker with automatic
management and piece requests disabled. Never download media on the MCP host.
Validate the info hash and paths, discard external trackers and web seeds,
and key cached files by hash. On cache miss return `torrent_unavailable`
for a possible magnet fallback. Unsafe metadata must fail closed.
No account data is sent to indexes or metadata caches.

## Manual Firefox search sharing

- An operator can explicitly share the current RuTracker results page with
  the bot from a separate stock Firefox profile. An extension reads only
  the active results tab on a user gesture. It sends the query and public
  release metadata to a local native host. It cannot accept searches,
  transport cookies or submit forms. The operator owns the login.
- When `RUTRACKER_SHARED_SEARCH_PATH` is set, `search_torrents` checks the
  last shared page before the regular cache for up to 15 minutes. Match the
  query ignoring case and whitespace. Only unscoped searches qualify. Sort
  by seeders and apply the requested minimum and limit. Do not put shared
  rows into the normal search cache. Ignore missing, expired or malformed
  snapshots and use the configured backend. Other tools are unchanged.

## Auth, cookie session & captcha

- `RUTRACKER_BACKEND=curl|playwright|firefox` selects the client. The default
  is `curl`. The `playwright` value selects Chromium over CDP.
- `firefox` launches Playwright's Firefox on the first uncached request with
  `RUTRACKER_FIREFOX_PROFILE` (default `.cache/firefox-profile`). Its profile
  must be separate from Chromium's. It uses the browser proxy, launch timeout,
  retry, idle and manual grace settings. It ignores Chromium executable and CDP
  settings. The MCP owns this browser and closes its context on idle or shutdown.
- Both browsers can sign in once through the visible login form when credentials
  are configured. Unresolved login forms return `manual_auth_required` and
  login captchas return `captcha_required`. Interactive checks require the
  operator on the same display. Firefox stays connected during the grace period
  because closing its Playwright context also closes the window. A successful
  manual test in stock Firefox does not imply a successful Playwright session.
- **Challenge ≠ logout.** Cloudflare gating and a logged-out session are separate
  failures with separate codes. A response carrying `cf-mitigated: challenge` (or,
  when headers are unreadable, the `Just a moment...` title) raises
  `CloudflareChallenge` → `ToolError(code="cloudflare_challenge", …)`; only an
  actual login form — or a `401`/`403` with no challenge marker — raises
  `ManualLoginRequired` → `manual_auth_required`. The header is authoritative when
  present. Both need noVNC, but the remedies differ: the challenge needs a Turnstile
  solve while the session stays valid, so reporting it as "authentication required"
  sends the operator after a problem that isn't there. Cloudflare challenges
  `/forum/tracker.php` (search) independently of `index.php` / `viewtopic.php`,
  so search can fail while the rest of the site loads fine and the account is
  still signed in.

- Login is `POST /forum/login.php` (rate-limited, captcha-prone). On success the
  client holds a `bb_session` cookie, persisted to `RUTRACKER_COOKIES_PATH` (default
  `.cache/cookies.json`) and reused across restarts — credentials aren't re-sent
  while the cookie is valid.
- **Auto-relogin:** an authed GET that returns the login page or HTTP `401`/`403`
  (rutracker currently uses `403` for a missing/expired session on
  `/forum/tracker.php`) triggers exactly **one** silent relogin + retry. A second
  auth failure is returned as an upstream error; there is no retry loop.
- **Captcha:** when rutracker answers a fresh login with a captcha
  (`cap_sid` / `name="cap_code"` markers), the client raises `LoginCaptchaRequired`,
  which the tool layer maps to `ToolError(code="captcha_required", …)`. The captcha
  cannot be solved automatically — recovery is manual (see MEMORY).
- Error taxonomy (`clients/rutracker.py`): `RutrackerError` (base), `LoginFailed`,
  `LoginCaptchaRequired`, `NotAuthenticated`, `ManualLoginRequired`,
  `CloudflareChallenge`. `_auth_error()` in `tools.py` maps these to
  `captcha_required` / `login_failed` / `not_configured` / `manual_auth_required` /
  `cloudflare_challenge`; other failures → `upstream_error`.

- **Tab hygiene (playwright backend):** the persistent profile outlives every MCP
  process, so tabs left by earlier runs accumulate until the host OOMs (2026-08-13:
  50 tabs, 3.8 GiB host). Two rules bound the count. (1) The client **adopts**
  `context.pages[0]` instead of opening its own tab, and closes it on `aclose()`
  only when it had to create one — a process killed mid-flight can no longer strand
  anything. (2) On connect the reaper closes **every** tab except the working one;
  the old rule (only `about:blank` and `Just a moment...`) never collected loaded
  rutracker pages. Chromium exits with its last tab, so the kept page is always one
  of the context's own.
- **The MCP can own Chromium (playwright backend).** With `RUTRACKER_BROWSER_PROFILE`
  set, the client launches Chromium as a subprocess on that
  profile at the first tool call and closes it after
  `RUTRACKER_BROWSER_IDLE_TIMEOUT_SECONDS` of inactivity — nothing runs between
  searches, and the session plus `cf_clearance` survive in the on-disk profile.
  Order of preference on connect: **attach** to a browser already listening on
  `RUTRACKER_BROWSER_CDP_URL` (the operator started `rutracker-browser.service` to
  sign in through VNC — the profile takes one process at a time), otherwise
  **launch** our own. A browser we merely attached to is never closed by the idle
  timer; only a browser we launched is. Leave the profile unset to get the old
  attach-only behaviour.
- **Operator grace.** `ManualLoginRequired` / `CloudflareChallenge` push the idle
  deadline out to `RUTRACKER_BROWSER_MANUAL_LOGIN_GRACE_SECONDS`, so the window the
  operator is sent to over noVNC does not vanish mid-fix. If it did lapse, starting
  `rutracker-browser.service` by hand gives a browser the MCP will attach to.
- **Lazy CDP connect (playwright backend):** the client connects on the first tool
  call, not at startup — `open()` is a no-op. Connect failures retry
  `RUTRACKER_BROWSER_CONNECT_ATTEMPTS` times with an exponential backoff and then
  surface as `upstream_error`; the next call tries again, and a closed working tab
  (browser restarted) reconnects transparently. Startup therefore no longer depends
  on Chromium already running.
- **Fatal startup errors kill the process.** `main()` catches anything escaping
  `asyncio.run` and exits non-zero via `os._exit(1)` (Playwright's driver keeps
  non-daemon threads alive, so a plain return can leave a live process that holds no
  port while systemd still reports `active (running)`).

## Parsing notes (gotchas)

- **Size parsing.** `_parse_size` uses `_SIZE_RE` over the size *cell* in search
  rows. On the **topic page** the whole-page regex once matched `<input size=5>` and
  returned `size_bytes=5` for a 75 GB release — `_parse_topic` now uses
  `_SIZE_LABELED_RE`, which only fires when the token follows a `Размер:` / `Size:`
  label. Multipliers in `_SIZE_MULT` (binary: KB=1024, …, TB=1024⁴).
- Seeders read from `b.seedmed`; `registered_at` normalised to ISO `YYYY-MM-DD`.

## Project structure

```
src/rutracker_torrent_mcp/
  server.py            # FastMCP entrypoint; registers the 4 tools; transport select
  tools.py             # *_impl tool funcs: validation, cache, error shaping
  context.py           # AppContext (settings + client + cache lifecycle)
  config.py            # Settings (pydantic-settings)
  models.py            # Pydantic tool I/O (extra="forbid")
  cache.py             # aiosqlite TTL cache (make_key/get/set)
  clients/rutracker.py # RutrackerClient: search/download/magnet/topic_info,
                        #   login, cookie persistence, HTML parsers
tests/                 # pytest + respx; HTML fixtures; integration marker
```

Package name: **`rutracker_torrent_mcp`**. Entry: `rutracker-torrent-mcp` →
`rutracker_torrent_mcp.server:main`.

## Future providers

The tool surface is tracker-agnostic. Adding noname-club / kinozal would only mean a
new file under `clients/`; tools, models, and cache stay as-is.

## Current state

All four tools implemented, tested, and wired into `server.py`. Deployed on the bot
host (systemd, `127.0.0.1:8767`). See `AGENTS/STATE.md` for the live snapshot.
