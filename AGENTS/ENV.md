# Environment

Repo-local environment notes. Cross-repo host facts, deploy commands, and
credentials layout live in `../AGENTS/ENV.md` — read that for hosts (dev box, bot
host `homesrv`, media host) and the prod cheat-sheet. This file lists only what is
specific to `rutracker-torrent-mcp`.

## Deploy target

Bot host (`r1117636`), systemd unit under user `movie`, bound to `127.0.0.1:8767`
(HTTP+SSE behind the shared `MCP_AUTH_TOKEN`). Local dev runs over `stdio`.

## Indexed deployment

Use the example `deploy/systemd/rutracker-torrent-mcp-index.conf` only with
trusted JacRed instances. The optional peers extra must be included on each
production sync. The unit disables the manual search snapshot so every
ordinary result has a stored hash. Other browser settings remain available
for scoped searches and unknown topic links.

```bash
sudo -u movie /usr/local/bin/uv sync --directory /opt/rutracker-torrent-mcp --frozen --no-dev --extra peers
sudo /usr/bin/install -m 644 /opt/rutracker-torrent-mcp/deploy/systemd/rutracker-torrent-mcp-index.conf /etc/systemd/system/rutracker-torrent-mcp.service.d/index.conf
sudo /usr/bin/systemctl daemon-reload
sudo /usr/bin/systemctl restart rutracker-torrent-mcp.service
```

For rollback move only `index.conf` outside the drop-in directory and repeat
the last two commands. No cookie, profile or cache migration is required.

## Env variables

| Name | Required | Default | Notes |
|---|:-:|---|---|
| `RUTRACKER_LOGIN` | forum | — | rutracker username. |
| `RUTRACKER_PASSWORD` | forum | — | rutracker password. |
| `RUTRACKER_COOKIES_PATH` |  | `.cache/cookies.json` | Persisted `bb_session` cookie jar (JSON). Manual captcha-recovery drop point — see `MEMORY.md`. |
| `RUTRACKER_PROXY_URL` |  | — | Optional SOCKS5/HTTP proxy if the host can't reach rutracker directly. |
| `RUTRACKER_BASE_URL` |  | `https://rutracker.org` | Override to a mirror (`.net`/`.nl`) only as a fallback. |
| `RUTRACKER_BACKEND` |  | `curl` | `curl`, `playwright` (Chromium), or `firefox`. |
| `RUTRACKER_FIREFOX_PROFILE` | | `.cache/firefox-profile` | Dedicated persistent Firefox profile. |
| `RUTRACKER_BROWSER_CDP_URL` |  | `http://127.0.0.1:9222` | CDP endpoint used by the Playwright backend. |
| `RUTRACKER_BROWSER_CONNECT_TIMEOUT_SECONDS` |  | `10` | Per-attempt CDP connection or Firefox launch timeout. |
| `RUTRACKER_BROWSER_CONNECT_ATTEMPTS` |  | `3` | CDP connect attempts before the call fails. |
| `RUTRACKER_BROWSER_CONNECT_BACKOFF_SECONDS` |  | `2` | Delay before the 2nd attempt; doubles each retry. |
| `RUTRACKER_BROWSER_PROFILE` |  | — | Chromium profile dir. Set ⇒ the MCP launches the browser itself and stops it when idle. Unset ⇒ attach-only over CDP. |
| `RUTRACKER_BROWSER_EXECUTABLE_PATH` |  | — | Chromium binary; default resolves through `PLAYWRIGHT_BROWSERS_PATH`. |
| `RUTRACKER_BROWSER_PROXY_URL` |  | — | Proxy for the launched browser (prod: `socks5://127.0.0.1:1080`). |
| `RUTRACKER_BROWSER_IDLE_TIMEOUT_SECONDS` |  | `300` | Idle time before a self-launched browser is shut down. |
| `RUTRACKER_BROWSER_MANUAL_LOGIN_GRACE_SECONDS` |  | `1800` | Keep-alive after `manual_auth_required` / `cloudflare_challenge`, so the operator can fix it over noVNC. |

Production also needs `DISPLAY=:99`, `HOME=/var/lib/rutracker-browser/home` and
`PLAYWRIGHT_BROWSERS_PATH=/var/lib/rutracker-browser/playwright` in the MCP unit —
all set by `deploy/systemd/rutracker-torrent-mcp-playwright.conf`, which also turns
`PrivateTmp` off (Xvfb's socket lives in the host `/tmp`).
| `MCP_AUTH_TOKEN` | for HTTP | — | Bearer token shared with the bot. |
| `MCP_TRANSPORT` |  | `stdio` | `stdio` \| `sse` \| `streamable-http`. |
| `MCP_HTTP_HOST` |  | `127.0.0.1` | Bind host for HTTP transports. |
| `MCP_HTTP_PORT` |  | `8767` | Bind port for HTTP transports. |
| `CACHE_PATH` |  | `.cache/rutracker.sqlite` | aiosqlite TTL cache. |
| `CACHE_TTL_SEARCH_SECONDS` |  | `3600` | `search_torrents` / `get_topic_info` TTL. |
| `CACHE_TTL_TORRENT_SECONDS` |  | `86400` | `.torrent` / magnet TTL. |

Never commit a real `.env`, `.cache/`, the cookie jar, or `*.sqlite` — all
gitignored. `.env.example` ships placeholders + obtain-instructions.

## Run & verify

```bash
uv sync
uv run python -m rutracker_torrent_mcp.server            # stdio
uv run pytest && uv run ruff check && uv run mypy src
RUN_FIREFOX_TEST=1 xvfb-run -a uv run pytest -m integration  # local browser fixture
npx @modelcontextprotocol/inspector uv run python -m rutracker_torrent_mcp.server
```

## Operator Firefox (manual share)

On the bot host, stock Firefox 162.0.2 lives under `/opt/rutracker-firefox/firefox`
with its GTK runtime under `/opt/rutracker-firefox/gtk`. The manual unit
`deploy/systemd/rutracker-firefox.service` uses Xvfb :99, no lifetime limit
and `/var/lib/rutracker-firefox/profile` (movie, 0700, Firefox session
restore enabled, SOCKS5 127.0.0.1:1080 with remote DNS). Keep it separate
from Playwright. The site controls login expiration. Use Firefox Quit for
a clean exit. To bring back the operator window, run
`sudo /usr/bin/systemctl start rutracker-firefox.service`.

Deployment from the updated production checkout:

```bash
sudo /usr/bin/install -m 644 /opt/rutracker-torrent-mcp/deploy/systemd/rutracker-firefox.service /etc/systemd/system/
sudo /usr/bin/install -d -o movie -g movie -m 700 /var/lib/rutracker-firefox /var/lib/rutracker-firefox/profile /var/lib/rutracker-firefox/.mozilla/native-messaging-hosts
sudo /usr/bin/install -m 644 /opt/rutracker-torrent-mcp/deploy/firefox/movie_handler.share_search.json /var/lib/rutracker-firefox/.mozilla/native-messaging-hosts/
sudo /usr/bin/install -m 755 /opt/rutracker-torrent-mcp/deploy/firefox/share-search.py /opt/rutracker-firefox/
sudo /usr/bin/install -d -m 755 /opt/rutracker-firefox/extension
sudo /usr/bin/install -m 644 /opt/rutracker-torrent-mcp/deploy/firefox/extension/* /opt/rutracker-firefox/extension/
sudo /usr/bin/systemctl daemon-reload
```

Open `about:debugging#/runtime/this-firefox`, choose Load Temporary Add-on
and select `/opt/rutracker-firefox/extension/manifest.json`. This [temporary
installation](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/)
lasts until Firefox closes. For permanent installation obtain a Mozilla
signature. The extension requests activeTab and nativeMessaging only.
The [native host](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging)
accepts a single message from the extension ID and atomically replaces
`$HOME/shared-search.json` (0600). Set `RUTRACKER_SHARED_SEARCH_PATH=/var/lib/rutracker-firefox/shared-search.json`
on rutracker-torrent-mcp and restart it. Unset the variable and restart
to turn off the integration. No Telegram bot config changes are needed.

## Firefox backend

Set `RUTRACKER_BACKEND=firefox` only for the process being tested. Keep a
separate cache during diagnostics. Use the existing display, writable temporary
space and a private, persistent `RUTRACKER_FIREFOX_PROFILE`. Under systemd
the profile must be in a writable path such as
`/var/lib/rutracker-browser/firefox-profile`. The manual browser unit starts
Chromium and is not needed by Firefox.

Install the build matching the service's Playwright version under the same
`PLAYWRIGHT_BROWSERS_PATH` as the MCP. Keep Chromium's pinned executable and
the two profile directories separate. GTK 3 is required on the bot host.
The temporary libraries used for the 2026-12-27 comparison are not a permanent
installation. Allow write access to `TMPDIR` for Playwright artifacts.
Firefox keeps its Playwright connection during manual checks. See
`AGENTS/STATE.md` before considering a production switch.

## Production browser updates

Both launchers share one persistent profile. The bot host pins Chrome for Testing
Stable separately from the Playwright package. Each unit has a host-local
`chrome-stable.conf` under `/etc/systemd/system/<unit>.service.d/`.

- `rutracker-torrent-mcp` sets `RUTRACKER_BROWSER_EXECUTABLE_PATH` to
  `/opt/rutracker-chrome/<version>/chrome-linux64/chrome`.
- `rutracker-browser` sets `PLAYWRIGHT_BROWSERS_PATH` to the corresponding
  `/opt/rutracker-chrome/<version>`. The manual launcher picks the first match
  in that directory, so keep exactly one build there.

Stage a new stable build alongside the old one and check it with the installed
Playwright on a temporary profile. Stop both browser launch paths before backing
up the closed profile under `/var/backups/rutracker-browser/`. Update both
drop-ins together, reload systemd, then start the MCP and verify a fresh search
and the browser version on loopback. Keep the manual unit stopped by default.
Roll back the profile together with the browser if a downgrade is needed.

## Manual browser login

The MCP starts Chromium on demand and stops it when idle, so most of the time no
browser is running. To sign in or solve a Turnstile:

```bash
sudo systemctl start rutracker-browser   # not enabled; manual login only
# …sign in through noVNC…
sudo systemctl stop rutracker-browser    # hand the profile back to the MCP
```

On `cloudflare_challenge` / `manual_auth_required` the MCP **disconnects its CDP
client** and leaves its spawned Chromium on the display for the grace window —
Turnstile loops while any CDP client is attached (see `MEMORY.md`), so the
hand-over browser is deliberately client-free. Just open the challenge link (or
noVNC) and solve; the next tool call re-attaches to the same process. The
`rutracker-browser.service` unit is only needed when the display is empty (the
grace window lapsed). While the unit runs it holds the profile lock and the MCP
attaches to it instead of spawning its own, so stop it when done.

Starting the unit while the MCP's browser is up is a no-op: Chromium sees the
single-instance lock, logs `Opening in existing browser session` and exits, leaving
the unit `inactive`. That's expected — the browser you want is already on the
display.

Production Chromium uses a persistent profile and exposes noVNC on loopback only.
Ubuntu 24.04 AppArmor blocks the downloaded Chromium user-namespace sandbox, so
the launcher uses `--no-sandbox`; containment is provided by the dedicated `movie`
account plus `NoNewPrivileges`, `ProtectSystem=strict`, and narrow writable paths.
On 2026-12-27 the live `rutracker-proxy.service` on the bot host connected to
`keeper@hel.wildcar.org`. The checked-in `deploy/systemd/rutracker-proxy.service`
still names the previous host `45.131.185.170`. Check the live unit before
redeploying. The SSH client provides loopback SOCKS5 (`-D 127.0.0.1:1080`, key at
`/var/lib/rutracker-proxy/id_ed25519`); the dedicated SSH key is restricted to
port forwarding on that host. Host drop-in `rutracker-torrent-mcp.service.d/proxy.conf` uses
`Wants=` + `After=` (not `Requires=`): a failing tunnel (e.g. changed host key after a
reinstall → `known_hosts` must be re-pinned, and the `.pub` re-added to the remote
`authorized_keys`) must not restart the MCP in a loop.
Two ways in:

1. **Telegram button (primary).** On `cloudflare_challenge` / `manual_auth_required`
   the bot mints a one-time token into `/var/lib/rutracker-challenge/token` and
   sends admins a «Пройти проверку» button → `https://rtcc.wildcar.org/enter/<token>`.
   nginx (`deploy/nginx/rtcc.wildcar.org.conf`) fronts loopback noVNC and asks
   `rutracker-challenge-gate.service` (`deploy/challenge-gate.py`, 127.0.0.1:6079)
   to validate the token/cookie via `auth_request`; everything unauthorized is a
   404. Token TTL 1800 s = the MCP's manual-login grace window.
2. **SSH fallback** from an operator workstation:

```bash
ssh -L 6080:127.0.0.1:6080 keeper@208.92.227.90
```

Open `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale`, complete the
Cloudflare check, and log in to rutracker. MCP uses a separate tab in that same
profile. VNC 5901 / noVNC 6080 / CDP 9222 stay loopback-only — the only public
face is the token-gated nginx vhost.
