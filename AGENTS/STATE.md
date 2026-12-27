# State

Repo-local snapshot. Overwrite each iteration. Cross-repo view in `../AGENTS/STATE.md`.

## Goal

MCP server exposing rutracker.org search + `.torrent`/magnet/topic-info to the
movie_handler bot, via authenticated HTML scraping.

## Now

- **2026-12-27 · Persistent operator Firefox and manual page sharing.**
  The signed-in profile moved to `/var/lib/rutracker-firefox/profile`.
  Firefox 162.0.2 reopened with the account signed in. A new search for
  `interstellar 2014` showed 51 matches. The temporary extension shared
  the first 50 through Native Messaging. A clean local MCP returned all
  50 without an upstream call and the installed Telegram handler composed
  10 buttons with delivery stubbed. Reload the extension after browser
  restarts (see AGENTS/ENV.md). Ordinary automated searches remain blocked.
- **2026-12-27 · Stock Firefox 162.0.2 with and without WebDriver.**
  At 12:49 UTC the maintainer's signed-in Firefox on Xvfb `:99` showed
  **51 results** for `interstellar 2014` via the forum's search box.
  The captcha image had initially returned HTTP 522 from `static.rutracker.cc`.
  Firefox already used the SSH SOCKS5 proxy on 127.0.0.1:1080 for that host.
  At 12:50 UTC the deployed bot's direct search handler called production
  Chromium MCP with the same query, limit 50 and a verified cache miss.
  It returned `cloudflare_challenge`. An isolated Playwright Firefox 151
  MCP also returned that code at 12:52 UTC.
- At 12:55 UTC the deployed bot handler called an isolated streamable HTTP
  MCP with a temporary Selenium 4.55.0 / geckodriver 0.37.1 page adapter.
  Stock Firefox 162.0.2 on the same display and proxy with a fresh profile
  received HTTP 403 (`cloudflare_challenge`) on the sorted tracker search.
  The maintainer confirmed the manual check looped. The manual and driven
  searches differed in profile, login state and request parameters, so
  this does not isolate a cause. No browser session was transferred.
  The same adapter against the local Dune fixture returned three results.
  The handler built one button after non-admin size filtering. Telegram
  delivery was stubbed. No production switch or WebDriver backend was shipped.
- **2026-12-27 · RuTracker search is blocked by a Cloudflare challenge loop.**
  The maintainer passed locally in Chrome 157 on Windows. On Xvfb `:99` the loop
  reproduced in Chrome 149 and 159, including stock Chrome 159 with a clean
  profile, sandbox enabled and no Playwright. Direct and proxied tests failed,
  even with the same public IPv4 as the working desktop (`48.103.191.128`).
- At 11:10 UTC the maintainer clicked the widget on
  [Cloudflare's own troubleshooter](https://debug.challenges.cloudflare.com/).
  It reported **Turnstile Failed Despite Passing All Checks**. Automation,
  clock, settings and connectivity checks passed. Xvfb uses Mesa llvmpipe
  and both Chrome versions disable WebGL. Its role in the failure is unknown.
- **Firefox passed on the same display and IPv4.** On 2026-12-27 at 11:36 UTC
  the maintainer passed the manual widget in stock Firefox 162.0.2 (temporary
  profile as `movie` on Xvfb `:99`, no automation, SOCKS5 127.0.0.1:11080).
  Cloudflare reported no automation, a synchronized clock, a reachable server
  and **Generic or Software Graphics Renderer** under Browser Settings.
  At 11:39 UTC the maintainer confirmed that both `rutracker.net` and
  `rutracker.org` passed on `/forum/viewforum.php?f=1958`. Neither Xvfb nor
  the renderer warning alone prevents a pass. The Chrome failure is unexplained.
- At 11:35 UTC `rutracker.org/myip` confirmed IPv4 `48.103.191.128` on port
  11080, consistent with Cloudflare's trace. Production port 1080 returned IPv6.
  `rutracker.net/myip` returned HTTP 502 on 11080 (Ray `a708054ea86dc8f4-ARN`)
  and timed out after 10 s on 1080. The forum on .net subsequently worked.
- At 11:36:37–40 UTC a confirmed cache miss through the production MCP
  (`search_torrents`, Interstellar 2014, min_seeders=3, limit=4) returned
  `cloudflare_challenge`. MCP released CDP and left one search tab in the
  manual `rutracker-browser.service`. Browser and bot settings are unchanged.
- **Firefox backend added and tested, production remains on Chromium.**
  `RUTRACKER_BACKEND=firefox` uses Playwright's own persistent Firefox and
  `RUTRACKER_FIREFOX_PROFILE`. All 50 tests passed, including a real headful
  Firefox exercising all four tools against local fixtures.
- **2026-12-27 · Same search and proxy comparison.** At 11:55 UTC the isolated
  FastMCP `search_torrents` call (Interstellar 2014, min_seeders=3, limit=4,
  verified empty cache, Firefox 151.0 from Playwright 1.61.0, SOCKS5 port
  1080) returned `cloudflare_challenge`. The maintainer confirmed a manual
  verification loop. At 11:59 UTC stock Firefox 162.0.2 with a fresh profile
  on the same display and proxy passed the manual check for the same
  `rutracker.org/forum/tracker.php` URL and reached `/forum/login.php`.
  This did not verify authenticated results. Browser build and automation
  differed between the two runs. No production config or profile was switched.
- The supplied legacy Python client POSTs to `tracker.php` for text search.
  Its API handles lookups by ID or hash. On 2026-12-27 `api.rutracker.org`
  and `api.t-ru.org` did not resolve on the bot host. At `api.rutracker.cc/v1/`
  docs returned "disabled" and get_peer_stats, get_tor_topic_data and
  get_tor_hash returned HTTP 200 with JSON error 1, "Temporarily disabled".
  No API fallback or Tor routing was enabled.
- The MCP owns Chromium: it spawns the browser as a plain subprocess serving the
  CDP port (run-browser.sh command line) at the first tool call, attaches over
  `connect_over_cdp`, and kills it after 5 min idle — nothing runs between
  searches. An operator-started `rutracker-browser.service` (manual login only,
  not enabled) wins the profile lock and is attached to instead, never shut down
  by us. On challenge/auth errors the client disconnects and leaves the process
  on the display for the 30-min grace window (Turnstile loops while a CDP client
  is attached), then re-attaches on the next tool call.
- Playwright mode keeps all protected requests inside one headful Chromium profile;
  missing auth returns `manual_auth_required`.
- Production uses Chrome for Testing Stable 159.0.8154.112 with the existing
  profile and loopback-only Xvfb/x11vnc/noVNC/CDP. The 2026-12-27 search opened
  a single Cloudflare challenge tab and released the browser for manual checking.
  The page kept looping after the upgrade, even with no active CDP connection
  and a fresh `cf_clearance` write. Search recovery remains unconfirmed.
  Verified 2026-08-13: exactly one tab
  before and after a browser restart, search + `.torrent` live through the MCP,
  and the MCP survives a browser restart without being restarted itself.
- The live SOCKS5 tunnel on the bot host uses `hel.wildcar.org`. See
  `AGENTS/ENV.md` for the difference from the checked-in unit.
- All four tools were live-verified before the incident. A `.torrent` download
  returned a valid 47,779-byte file.
- Harness migrated to the `agent-template` layout.
- Cloudflare challenges are now reported separately from a logged-out session
  (`cloudflare_challenge` vs `manual_auth_required`), keyed off the `cf-mitigated`
  response header. Previously every Turnstile interstitial claimed the session
  needed re-authentication, which was wrong and unactionable.
- Tab growth closed by construction: the client adopts `context.pages[0]` instead
  of opening a tab, and the reaper now closes everything except that working page.
- CDP connect is lazy (first tool call) with retries + backoff; startup no longer
  depends on the browser being up, and a browser restart self-heals.
- A fatal startup error now exits non-zero (`os._exit(1)`), so `Restart=on-failure`
  actually fires instead of leaving a live process with no listening port.
- `rutracker-browser.service` is memory-capped (`MemoryHigh=768M`, `MemoryMax=1G`);
  `ExecStartPre` wipes Chromium's session-restore state and the launcher no longer
  passes a startup URL.
- Challenge solving is one tap from a phone: token-gated public noVNC at
  `rtcc.wildcar.org` (`deploy/challenge-gate.py` + `deploy/nginx/` vhost +
  `rutracker-challenge-gate.service`); the Telegram bot mints the links, and the
  MCP hands over a client-free browser automatically — no operator SSH needed.
- The browser backend signs itself back in: a page carrying the login form makes
  it POST `/forum/login.php` with `RUTRACKER_LOGIN` / `RUTRACKER_PASSWORD` once
  and replay the request (`dl.php` gets the same single retry). Only a captcha
  (`captcha_required`), rejected credentials or a Cloudflare gate still reach a
  human — `manual_auth_required` now means the form could not fix it. The fill
  targets the visible login form: rutracker renders the credentials twice, and a
  page-level selector matches both, which Playwright's strict mode rejects.

## Next

1. Investigate the manual Chrome failure separately. If it persists, collect
   the time, Ray ID and error code from the failed widget. Follow
   [Cloudflare's diagnostic guidance](https://developers.cloudflare.com/cloudflare-challenges/troubleshooting/challenge-solve-issues/)
   for a support report. Keep any HAR and console logs private.
2. Keep the Firefox backend opt-in. The stock WebDriver trial also failed
   the live search. A browser version change alone is insufficient.
   The comparison used temporary browser builds and GTK libraries. See `AGENTS/ENV.md` before deployment.
   Verify a fresh authenticated `search_torrents` with actual results before
   changing production. A public forum page or login redirect is insufficient.
   Stop the manual Chromium service when the operator is finished with it.
- (when needed) Additional trackers under `clients/` (noname-club, kinozal).

## Open questions

- —

## Deferred

- —
