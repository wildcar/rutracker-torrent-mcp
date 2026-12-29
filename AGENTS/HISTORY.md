# History

Newest first. Each entry ≤5 lines using the format defined in `AGENTS.md`.

---

## 2026-12-29 · Fix mypy in CI
- What: Annotated the libtorrent metadata as `bytes`.
- Why: CI installs without the `peers` extra, so mypy saw `Any` and failed every push since 2026-12-27.
- Files: src/rutracker_torrent_mcp/clients/peer_metadata.py, AGENTS/{HISTORY,MEMORY}.md
- Next: None.

## 2026-12-29 · Rate-limited fallback index
- What: `RUTRACKER_FALLBACK_INDEX_URL` (jac-red.ru) is asked only after an empty or failed search. Spaced, cached for 6 h, silenced for 30 min after a failure.
- Why: jr.maxvol.pro is the only working index, and jac-red.ru times out under frequent requests.
- Files: src/rutracker_torrent_mcp/{clients/index,config,context}.py, deploy/systemd/, tests/test_index.py, README.md, .env.example, AGENTS/
- Next: Watch how often it answers.

## 2026-12-29 · Register pasted magnets
- What: New `register_magnet` tool. Topic tools answer `topic_not_indexed` for unknown topics when indexes are configured.
- Why: The forum answers with an endless Cloudflare challenge, and a magnet already holds the hash and title.
- Files: src/rutracker_torrent_mcp/{clients/index,tools,server}.py, tests/test_index.py, README.md, AGENTS/
- Next: Find a source that maps topic ids to hashes.

## 2026-12-29 · Find titles that mix scripts
- What: An empty index search retries with the longest word and matches the other words locally. Live: «Мамма MIA! 2008» 0 → 14 releases, first .torrent verified.
- Why: The card title «Мамма MIA!» is part Cyrillic, part Latin. JacRed matches the whole phrase, so the bot reported no torrents.
- Files: src/rutracker_torrent_mcp/clients/index.py, tests/test_index.py, AGENTS/{SPEC,STATE,HISTORY}.md
- Next: Deploy. Find a second working index, jac.black answers every query with an empty result.

## 2026-12-27 · Autonomous RuTracker video lookup
- What: Added JacRed search, persistent topic mapping, verified torrent caches and optional BEP 9 metadata. Tested five live titles and peer recovery.
- Why: Both tracker.php and dl.php required interactive verification. The JSON v1 service was unavailable.
- Files: src/rutracker_torrent_mcp/, tests/test_index.py, deploy/systemd/, pyproject.toml, uv.lock, .env.example, README.md, AGENTS/
- Next: Verify production MCP and monitor index coverage.

## 2026-12-27 · Share a search page from persistent operator Firefox
- What: Added a manual Firefox unit, a click-to-share extension, native receiver and 15-minute exact-query lookup. Verified 50 real releases and 10 bot buttons.
- Why: Retain the operator profile across restarts and use results explicitly shared from a signed-in search.
- Files: deploy/{firefox,systemd}, src/rutracker_torrent_mcp/{shared_search,clients/rutracker,tools,config}.py, tests, README.md, .env.example, AGENTS/
- Next: Obtain a signed add-on for permanent installation if needed. Topic and download calls still use the configured backend.

## 2026-12-27 · Test stock Firefox 162 through the bot search handler
- What: Manual search showed 51 results. A temporary WebDriver adapter reached Cloudflare HTTP 403. The local fixture returned three releases and one eligible button.
- Why: Check the same Firefox build through the MCP before changing production.
- Files: AGENTS/{STATE,HISTORY}.md
- Next: Keep Chromium in production until a supported browser integration returns fresh authenticated results.

## 2026-12-27 · Add Firefox as a separate backend and test search
- What: Added a persistent Firefox profile and tests for all four tools. Live Playwright Firefox looped on Cloudflare. Stock Firefox reached login.
- Why: Compare the same search URL and proxy with independent profiles. The legacy API does not provide the attached client's search.
- Files: src/rutracker_torrent_mcp/{clients/browser,config,context,tools}.py, tests/test_firefox.py, .env.example, README.md, AGENTS/
- Next: Keep Chromium in production until a fresh authenticated search succeeds.

## 2026-12-27 · Firefox passed Turnstile and both forums on Xvfb
- What: Manual Firefox passed despite the software renderer warning. An uncached production Chrome search still returned cloudflare_challenge.
- Why: Compare browsers on the same display and IPv4 without changing the production profile or bot routing.
- Files: AGENTS/{STATE,HISTORY}.md
- Next: Collect Chrome failure details for support and verify a fresh MCP search after manual recovery.

## 2026-12-27 · Hand off the Turnstile investigation
- What: Reproduced the failure on Cloudflare's own diagnostic page in stock Chrome with the same public IPv4 as the working desktop.
- Why: All four environment checks passed but the manual widget failed outside RuTracker too.
- Files: AGENTS/{STATE,ENV,HISTORY}.md
- Next: Compare Firefox in noVNC on the same route, then verify production search separately.

## 2026-12-27 · Update the shared browser to Chrome for Testing Stable
- What: Pinned both host launchers to 159.0.8154.112, backed up the closed 149 profile and verified the new browser via MCP.
- Why: The noVNC challenge kept looping on Chrome 149. It still repeated on 159 with a writable profile and no connected CDP client.
- Files: Host systemd drop-ins, AGENTS/{ENV,STATE,HISTORY}.md
- Next: Verify search once the manual challenge succeeds.

## 2026-09-29 · Proxy flapping no longer restarts the MCP
- What: host drop-in `proxy.conf` now `Wants=` (was `Requires=`) `rutracker-proxy.service`; re-pinned the proxy host key after the remote server was reinstalled.
- Why: proxy failed host-key check ~15k times; `Requires=` restarted the MCP every ~5s, so bot searches hit reconnects / 60s timeouts.
- Files: `AGENTS/{ENV,HISTORY}.md` (drop-in itself lives on the host).
- Next: —
- Update: the proxy server moved to `45.131.185.170` (wildcar.org); unit, known_hosts and docs updated, tunnel + rutracker verified (HTTP 200).

---

## 2026-09-12 · Auto-login had to pick a form
- What: the login fill is scoped to the *visible* `form:has(input[name=login_username])` (`.first` within it) instead of a bare page-level selector, and every give-up path now logs (`browser.auto_login*`).
- Why: rutracker renders the credentials twice (top-bar + page form), so the bare selector matched two elements, Playwright's strict mode refused, and the silent `return False` looked exactly like a session nothing could fix. Live-verified: signs in and searches.
- Files: `src/rutracker_torrent_mcp/clients/browser.py`, `tests/test_browser.py`, `AGENTS/{STATE,HISTORY}.md`.
- Next: —

---

## 2026-09-12 · Browser backend logs itself back in
- What: `PlaywrightRutrackerClient` takes the configured credentials and fills `/forum/login.php` in the tab when a response carries the login form, then replays the request once; `dl.php` retries the same way. Captcha (`cap_sid` / `cap_code*`), a form that comes back, or a Cloudflare gate still hand over to the operator.
- Why: only the curl backend could log in, so every expired `bb_session` under the playwright backend became a VNC trip to type a password the server already had.
- Files: `src/rutracker_torrent_mcp/{clients/browser.py,context.py}`, `tests/test_browser.py`, `AGENTS/{STATE,HISTORY}.md`.
- Next: —

---

## 2026-08-21 · Detachable browser: spawn + connect_over_cdp
- What: self-launched Chromium is now a plain subprocess on the CDP port (run-browser.sh command line) attached via `connect_over_cdp`; on challenge/auth errors the client disconnects, leaving a client-free browser on the display for the grace window; idle shutdown kills the subprocess.
- Why: Turnstile loops while a CDP client is attached, and a `launch_persistent_context` browser dies with its client — the challenge link needed operator SSH to work.
- Files: `src/rutracker_torrent_mcp/clients/browser.py`, `src/rutracker_torrent_mcp/tools.py`, `tests/test_browser.py`, `AGENTS/{ENV,MEMORY,STATE,HISTORY}.md`, `README.md`.
- Next: —

---

## 2026-08-21 · Turnstile-loop root cause: attached CDP client
- What: documented that Turnstile loops while Playwright/CDP is attached; challenge flow corrected to restart-MCP → `rutracker-browser.service` → solve → stop; deferred a detachable-browser refactor.
- Why: first live run of the challenge link looped in the MCP's grace-window browser; solving in a client-free Chromium passed, and the `cf_clearance` was honored by the Playwright browser afterwards (verified via `search_torrents` over HTTP).
- Files: `AGENTS/{MEMORY,ENV,STATE,HISTORY}.md`.
- Next: detachable self-launched browser (see Deferred).

---

## 2026-08-21 · Token-gated public noVNC for challenge solving
- What: `deploy/challenge-gate.py` (loopback token gate, stdlib), `rutracker-challenge-gate.service`, and nginx vhost `rtcc.wildcar.org` fronting noVNC via `auth_request`; unauthorized → 404.
- Why: Turnstile solving needed an operator SSH tunnel; now the Telegram bot hands admins a one-time 30-min link that works from a phone.
- Files: `deploy/challenge-gate.py`, `deploy/systemd/rutracker-challenge-gate.service`, `deploy/nginx/rtcc.wildcar.org.conf`, `AGENTS/{ENV,STATE,HISTORY}.md`, `README.md`.
- Next: —

---

## 2026-08-13 · MCP owns Chromium: launch on demand, stop when idle
- What: `launch_persistent_context` on the shared profile when `RUTRACKER_BROWSER_PROFILE` is set, closed after 5 min idle (30 min grace after an auth/challenge error); attach over CDP first so an operator's browser wins the profile lock. `rutracker-browser.service` demoted to a manual-login aid (no `[Install]`, `Restart=no`, disabled); MCP drop-in gains `DISPLAY`/profile/proxy env, `PrivateTmp=false` and the memory cap; MCP unit committed.
- Why: The browser is only needed during a request — session + `cf_clearance` live in the profile — so an around-the-clock headful Chromium was the OOM risk and forced `Requires=` on a second unit.
- Files: `src/rutracker_torrent_mcp/{clients/browser.py,config.py,context.py}`, `deploy/systemd/*`, `tests/test_browser.py`, `.env.example`, `README.md`, `AGENTS/{SPEC,ENV,STATE,HISTORY}.md`.
- Next: —

## 2026-08-13 · Deploy the OOM fixes to the bot host
- What: `370c14a` live on `r1117636`: unit copied to `/etc/systemd/system`, `daemon-reload`, browser + MCP restarted. Verified 1 tab before/after a browser restart (was 3), `MemoryMax=1G` on the cgroup, live search + 13 KB `.torrent` through `127.0.0.1:8767`, and reconnect after a browser restart with the MCP untouched.
- Why: The 18:24 OOM fixes are only worth anything on the host.
- Files: production `/etc/systemd/system/rutracker-browser.service`, `/opt/rutracker-torrent-mcp`; `AGENTS/{STATE,HISTORY}.md`.
- Next: Watch tab count and cgroup memory over the next few searches.

## 2026-08-13 · Bound Chromium: adopt one tab, lazy connect, memory cap
- What: Client adopts `context.pages[0]` (closes it only if it created it); reaper closes every tab but the working one; CDP connect moved to first tool call with retries/backoff; fatal startup errors `os._exit(1)`; browser unit gets `MemoryHigh/MemoryMax` + a session-restore wipe in `ExecStartPre`, launcher drops its startup URL.
- Why: 18:24 the host OOMed on 50 tabs in the persistent Chromium; the MCP then died at 18:25:50 on a 30 s `connect_over_cdp` timeout but stayed alive with no listening port, so systemd reported `active (running)` and never restarted it.
- Files: `src/rutracker_torrent_mcp/{clients/browser.py,config.py,context.py,server.py}`, `deploy/{run-browser.sh,reset-browser-profile.sh,systemd/rutracker-browser.service}`, `tests/test_browser.py`, `.env.example`, `AGENTS/{SPEC,ENV,STATE,HISTORY}.md`.
- Next: Deploy on the bot host; consider letting the MCP own Chromium via `launch_persistent_context` (STATE → Deferred).

## 2026-08-08 · Split Cloudflare challenge from logout; fix tab leak
- What: New `CloudflareChallenge` → `cloudflare_challenge` code, keyed off the `cf-mitigated` header; `ManualLoginRequired` now means only a real logout. Client became an async context manager and reaps stranded `about:blank`/challenge tabs on `open()`.
- Why: Search returned `manual_auth_required` while the session was valid (`logged_in_as=wildcar`, `index.php` 200) — Cloudflare was challenging `tracker.php` alone; the message sent the operator to a non-existent login problem. 11 tabs had leaked in prod, two burning CPU on stuck Turnstile.
- Files: `src/rutracker_torrent_mcp/clients/{browser,rutracker}.py`, `src/rutracker_torrent_mcp/tools.py`, `tests/test_browser.py`, `AGENTS/{SPEC,STATE,HISTORY}.md`.
- Next: —

## 2026-07-29 · Commit rutracker-proxy.service into deploy/systemd
- What: Added the SOCKS5-tunnel unit (host copy of `/etc/systemd/system/rutracker-proxy.service`) so `deploy/systemd/` is self-contained; `rutracker-browser.service` already `Requires=` it.
- Why: The browser unit referenced a unit that existed only on the host; no secrets involved (key path only).
- Files: `deploy/systemd/rutracker-proxy.service`, `AGENTS/{ENV,STATE,HISTORY}.md`.
- Next: —

## 2026-07-29 · Deploy and authorize persistent browser backend
- What: Deployed Chromium/Xvfb/noVNC/CDP, authenticated the profile, restricted the SSH key to forwarding, and live-tested all four tools.
- Why: Complete the Cloudflare-compatible Rutracker recovery end to end.
- Files: production systemd/env/profile; `AGENTS/STATE.md`.
- Next: Reopen noVNC only when MCP reports `manual_auth_required`.

## 2026-07-29 · Persistent Playwright backend with manual noVNC login
- What: Added a CDP Playwright client, persistent Chromium/Xvfb/noVNC units, browser-only torrent fetches, config/docs, and tests.
- Why: Cloudflare binds clearance to the real browser fingerprint, so exported cookies fail in `curl_cffi`.
- Files: `clients/browser.py`, `context.py`, `config.py`, `tools.py`, `deploy/`, `tests/test_browser.py`, docs/env.
- Next: Deploy, log in through SSH-forwarded noVNC, and live-test all MCP tools.

## 2026-07-29 · Recover expired rutracker sessions returned as HTTP 403
- What: Protected GETs now relogin once on login pages or HTTP 401/403; concurrent failures share the refreshed cookie and a second 403 stops.
- Why: `/forum/tracker.php` changed expired-session behavior from a login form to HTTP 403, breaking torrent search.
- Files: `clients/rutracker.py`, `tests/test_tools.py`, `tests/test_parsing.py`, `README.md`, `AGENTS/{SPEC,STATE,HISTORY}.md`.
- Next: Deploy on the bot host and verify a live search refreshes the stale cookie.

## 2026-06-23 · Migrate to agent-template harness
- What: Added `AGENTS.md`, `CLAUDE.md` pointer, `AGENTS/{SPEC,STATE,HISTORY,MEMORY,ENV}.md`, `docs/adr/TEMPLATE.md`; folded `history.md`/`env.md`.
- Why: Adopt the standard workspace harness; keep repo-local context authoritative inside the repo.
- Files: `AGENTS.md`, `CLAUDE.md`, `AGENTS/*`, `docs/adr/TEMPLATE.md`; removed `history.md` (`env.md` absent).
- Next: Resume feature work under the new structure.

## 2026-04-26 · Anchor topic-page size parser on the «Размер» label
- What: Added `_SIZE_LABELED_RE`; `_parse_topic` now requires a `Размер:`/`Size:` label before the size token.
- Why: Whole-page `_SIZE_RE` matched stray `B`/`KB`/… tokens (CSS, scripts) → `size_bytes=5` for a 75 GB release.
- Files: `clients/rutracker.py`.
- Next: `_parse_search` untouched (already scopes to the size cell).

## 2026-04-26 · `get_topic_info(topic_id)` tool
- What: New `RutrackerClient.topic_info` + `TopicInfo`/`GetTopicInfoResponse` models + `get_topic_info_impl`; wired as 4th MCP tool.
- Why: Bot needs cheap topic title + forum context (no `.torrent`) when a user pastes a rutracker URL — feeds the composite media-id pipeline.
- Files: `clients/rutracker.py`, `models.py`, `tools.py`, `server.py`, `tests/fixtures/tracker_topic.html`.
- Next: Title required → `not_found`; same caching/auth-error shaping as the other tools.
