# rutracker-torrent-mcp

MCP server that searches **rutracker.org** and downloads `.torrent` files.
Video search can use public indexes without signing in. The original backend uses the authenticated forum page. The v1 API's lookups by topic ID
or hash do not provide this free-text search.

## Browser-free video search

```bash
uv sync --frozen --extra peers
export RUTRACKER_INDEX_URLS='["https://jac.black","https://jr.maxvol.pro"]'
export RUTRACKER_PEER_METADATA=true
uv run --extra peers python -m rutracker_torrent_mcp.server
```

The [JacRed Native API](https://github.com/jacred-fdb/jacred/blob/main/docs/api-reference/native.mdx)
receives the title and tracker name. Configure trusted endpoints only.
They supply the topic-to-hash mapping. The video catalog can be incomplete,
and seeder counts and updates can lag behind RuTracker. We keep canonical
RuTracker URLs, prefer the latest update per topic and filter by year locally.
Successful results remain available for seven days during outages. Both
indexes failing on a new title returns an upstream error. A scoped search
still uses the forum backend. A topic absent from the local index returns
`topic_not_indexed`: pass its magnet to `register_magnet`.

After selection, `get_torrent_file` requests metadata by hash from
[iTorrents](https://itorrents.net/), optionally peers, then
[Torrage](https://torrage.info/). The optional [BEP 9](https://www.bittorrent.org/beps/bep_0009.html)
worker contacts trackers, DHT and peers directly, exposing this host's IP
and the requested hash. It runs in a separate process with file downloads
disabled. Leave `RUTRACKER_PEER_METADATA` off to use HTTPS caches only.
Search and metadata requests carry no forum credentials.

The returned .torrent keeps the verified info dictionary and uses known
public trackers and the canonical topic URL. It has no account passkey.
If no source supplies matching metadata, `torrent_unavailable` lets the bot
request the indexed magnet for a new download. Unsafe file paths are rejected.
`RUTRACKER_FALLBACK_INDEX_URL` adds an index that is asked rarely, only when the others find nothing.
Set `RUTRACKER_INDEX_URLS=[]` to return to forum access for all tools.

## Tools

### `search_torrents(query, category=None, min_seeders=0, limit=10)`

Free-text search. Sort order is fixed (**seeders descending**); `min_seeders`
filters locally after the tracker reply. Returns up to `limit` rows (cap 50).
Each row carries `topic_id`, title, forum, size, seeders, leechers, downloads,
registered date, parsed quality (`1080p`, `2160p`, `WEB-DL`, …), and an
`hdr` flag.

### `get_torrent_file(topic_id)`

In forum mode, downloads the `.torrent` via `/forum/dl.php?t=...`. Returns the raw bytes
**base64-encoded** along with the filename the tracker suggests. An
authenticated session is required; if the current cookie expired the client
relogins once and retries. This applies both to login-page responses and to
HTTP `401`/`403`, which rutracker uses for missing or expired sessions.

### `get_magnet_link(topic_id)`

Returns the indexed magnet or parses the link from the topic page.

### `get_topic_info(topic_id)`

Fetches topic metadata — title, forum, size, registered date, and the
canonical topic URL — **without** downloading the `.torrent`. Used to resolve
a pasted rutracker topic URL into a release the metadata flow can match.

## Share a page from stock Firefox

This opt-in path uses the operator's current search page. Open a search on
`https://rutracker.org/forum/tracker.php` in Firefox, then click the
extension or press **Alt+Shift+Y**. A number on the badge confirms how
many rows the native host received. A red exclamation mark means the page
could not be shared. No automatic navigation, login or cookie export occurs.

For the next 15 minutes, request the same title in the bot and choose
«Искать на rutracker». The most recently shared page supplies up to 50
releases, sorted by seeders and subject to normal bot filters. Matching
ignores case and whitespace. All clients requesting that query can see
the release metadata. The next share replaces the file. After expiry
the file is ignored. A different query or category uses the regular
search path. Opening a topic and downloading still use the regular backend.

See `AGENTS/ENV.md` for the manual systemd service, temporary extension
installation and native messaging host. The Firefox profile persists
across restarts. A temporary add-on must be loaded again after a restart.

## Firefox

Select `RUTRACKER_BACKEND=firefox` to run all four tools in a visible,
persistent Firefox window. This uses [Playwright's Firefox build](https://playwright.dev/python/docs/browsers#firefox).
A system Firefox installation cannot substitute for that build. On a host
with the required browser libraries, install it in the runtime user's
Playwright browser directory and run the server with a working display.

```bash
uv run playwright install firefox
RUTRACKER_BACKEND=firefox uv run python -m rutracker_torrent_mcp.server
```

The first uncached call starts Firefox. Its profile defaults to
`.cache/firefox-profile`. Keep it private and separate from any Chromium profile.
Firefox ignores the Chromium executable path and CDP endpoint. Both browsers
use the same proxy, timeout, retry and idle settings. Use a separate `CACHE_PATH`
when comparing backends so an earlier response cannot mask a failed request.

On `cloudflare_challenge` or `manual_auth_required` the window remains open for
the configured grace period. Use the same display for any manual interaction.
Firefox remains attached to Playwright until the context closes. Cloudflare
[does not support automated browsers for production challenges](https://developers.cloudflare.com/cloudflare-challenges/reference/supported-browsers/).
A manual check can loop even when stock Firefox works. No challenge is solved
automatically. A browser restart or idle shutdown closes the window.

## Chromium and login

Production can use `RUTRACKER_BACKEND=playwright`. In this mode MCP connects to
a persistent headful Chromium over loopback CDP; search, topic pages, magnets and
`.torrent` downloads all stay inside the same browser context. Initial login and
future Cloudflare challenges are completed manually through noVNC — normally via
the one-time link the Telegram bot sends admins (`deploy/challenge-gate.py` +
`deploy/nginx/rtcc.wildcar.org.conf` gate the public vhost; unauthorized → 404),
or over an SSH tunnel as a fallback:

```bash
ssh -L 6080:127.0.0.1:6080 keeper@208.92.227.90
```

Then open `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale`. The Chromium
profile survives service and host restarts. A session requiring operator action
returns `manual_auth_required`.

With `RUTRACKER_BROWSER_PROFILE` set, MCP spawns Chromium itself on the first tool
call (a plain subprocess serving the CDP port — the same command line as
`deploy/run-browser.sh`) and kills it after `RUTRACKER_BROWSER_IDLE_TIMEOUT_SECONDS`
— between searches nothing runs, and the session lives in the profile on disk. On
`cloudflare_challenge` / `manual_auth_required` the MCP disconnects its CDP client
and leaves the browser on the display for the grace window: Turnstile fails in a
loop while any CDP client is attached, so the hand-over browser is deliberately
client-free, and the next tool call re-attaches. If a browser is already listening
on the CDP endpoint (the operator started `rutracker-browser.service` to sign in),
MCP attaches to that one instead and never shuts it down. Either way it
works inside the tab that is already open and closes every other tab it finds — the
browser is not allowed to accumulate tabs, which once OOMed the host.

rutracker sometimes responds to a fresh login with a captcha. The tool layer
translates that into a structured error:

```json
{ "error": { "code": "captcha_required", "message": "..." } }
```

For the curl backend, log in manually in a browser, export the `bb_session` cookie, and
drop it into `RUTRACKER_COOKIES_PATH` (default `.cache/cookies.json`) as a
small JSON map:

```json
{ "bb_session": "..." }
```

On restart the client reuses the cookie and never asks for credentials. An
expired cookie triggers one silent relogin attempt; the request is retried once
and never loops.

## Env variables

| Name | Required | Default | Notes |
|---|:-:|---|---|
| `RUTRACKER_LOGIN` | forum | — | rutracker username. |
| `RUTRACKER_PASSWORD` | forum | — | rutracker password. |
| `RUTRACKER_COOKIES_PATH` |  | `.cache/cookies.json` | Persisted cookie jar. |
| `RUTRACKER_PROXY_URL` |  | — | Optional SOCKS5/HTTP proxy. |
| `RUTRACKER_BASE_URL` |  | `https://rutracker.org` | Override to a mirror if needed. |
| `RUTRACKER_BACKEND` |  | `curl` | `curl`, `playwright` (Chromium), or `firefox`. |
| `RUTRACKER_SHARED_SEARCH_PATH` | | unset | Operator-shared JSON page. |
| `RUTRACKER_FIREFOX_PROFILE` | | `.cache/firefox-profile` | Private Firefox profile directory. |
| `RUTRACKER_BROWSER_CDP_URL` |  | `http://127.0.0.1:9222` | Persistent Chromium CDP endpoint. |
| `RUTRACKER_BROWSER_CONNECT_TIMEOUT_SECONDS` |  | `10` | Per-attempt CDP connection or Firefox launch timeout. |
| `RUTRACKER_BROWSER_CONNECT_ATTEMPTS` |  | `3` | Browser connection or launch attempts per tool call. |
| `RUTRACKER_BROWSER_CONNECT_BACKOFF_SECONDS` |  | `2` | Backoff before the retry; doubles. |
| `RUTRACKER_BROWSER_PROFILE` |  | — | Profile dir; set ⇒ MCP launches/stops Chromium itself. |
| `RUTRACKER_BROWSER_EXECUTABLE_PATH` |  | — | Chromium binary (else via `PLAYWRIGHT_BROWSERS_PATH`). |
| `RUTRACKER_BROWSER_PROXY_URL` |  | — | Proxy for the launched browser. |
| `RUTRACKER_BROWSER_IDLE_TIMEOUT_SECONDS` |  | `300` | Idle shutdown for a self-launched browser. |
| `RUTRACKER_BROWSER_MANUAL_LOGIN_GRACE_SECONDS` |  | `1800` | Keep-alive after an auth/challenge error. |
| `MCP_AUTH_TOKEN` | for HTTP | — | Bearer token shared with the bot. |
| `MCP_TRANSPORT` |  | `stdio` | One of `stdio`, `sse`, `streamable-http`. |
| `MCP_HTTP_HOST` |  | `127.0.0.1` | Bind host for HTTP transports. |
| `MCP_HTTP_PORT` |  | `8767` | Bind port for HTTP transports. |
| `CACHE_TTL_SEARCH_SECONDS` |  | `3600` | Cache lifetime for `search_torrents`. |
| `CACHE_TTL_TORRENT_SECONDS` |  | `86400` | Cache lifetime for `.torrent`/magnet. |

## Future providers

The MCP surface is tracker-agnostic — the `Trailer`-style `source` field is
absent because the current signature only needs one tracker, but the
`clients/` module is the only place that would need a new file to add
another tracker (noname-club, kinozal, …). Tools, models, and cache keep as
they are.

## Tests

```bash
uv run pytest                 # unit tests, HTML fixtures + respx
RUN_FIREFOX_TEST=1 xvfb-run -a uv run pytest -m integration  # Firefox with a local fixture
```
