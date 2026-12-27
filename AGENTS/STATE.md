# State

Repo-local snapshot. Overwrite each iteration. Cross-repo view in `../AGENTS/STATE.md`.

## Goal

MCP server exposing rutracker.org search + `.torrent`/magnet/topic-info to the
movie_handler bot, via authenticated HTML scraping.

## Now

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
- The production Chrome profile and bot routing remain separate from the
  temporary comparison. The manual `rutracker-browser.service` was still active
  at 11:25 UTC and holds the shared profile until stopped.
- Four tools live and tested: `search_torrents`, `get_torrent_file`,
  `get_magnet_link`, `get_topic_info`.
- Selectable `curl` and persistent Playwright backends are implemented.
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

1. **Test Firefox in the same noVNC session on `r1117636`.** Use a clean
   temporary profile as `movie` on `:99`. Keep the bot and its Chrome profile
   unchanged. Check the temporary services first. On 2026-12-27
   `rutracker-chrome-hel.service` expires around 11:35 UTC and
   `rutracker-hel-check.service` around 11:54 UTC. The latter provided loopback
   SOCKS5 at `127.0.0.1:11080` using `/run/rutracker-hel-check/ipv4.json`.
   Verify the comparison address at `https://rutracker.net/myip` before testing.
   The production port 1080 usually returns IPv6. Use a fresh noVNC link if needed.
2. Open `https://debug.challenges.cloudflare.com/` in Firefox. Have the
   maintainer click once and record the widget result separately from the four
   diagnostics. If successful, check `https://rutracker.net/forum/viewforum.php?f=1958`.
   If it fails, save the error and time for support. No login is needed.
3. Close the temporary test browser when done. Only a fresh, uncached
   `search_torrents` result through the production MCP confirms recovery.
- (when needed) Additional trackers under `clients/` (noname-club, kinozal).

## Open questions

- —

## Deferred

- —
