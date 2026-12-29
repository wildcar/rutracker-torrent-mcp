# State

## Goal

Resolve RuTracker video searches, topic previews and torrent files without
an operator. Preserve the MCP tools and numeric topic IDs.

## Now

- 2026-12-27. JacRed Native search and hash-based metadata retrieval tested
  on the bot host with a fresh SQLite DB, no login and no shared page.
  Interstellar 2014, Dune 2021, Breaking Bad, Sintel and Big Buck Bunny
  returned valid files after reopening the DB. The isolated peer worker
  also recovered topic 5955873 with HTTP metadata disabled.
- 2026-12-29. Empty searches retry by the longest word («Мамма MIA!»).
  Deployed.
- 2026-12-29. `register_magnet` added. Unknown topics return
  `topic_not_indexed` instead of opening the forum. The v1 API is still
  disabled, so a bare link of an unindexed topic cannot be resolved.
- 2026-12-29. jac.black returns `{}` for every query (even «Дюна»), so
  jr.maxvol.pro is the only effective index. jac-red.ru answered two queries,
  then timed out repeatedly, so it is only the rate-limited fallback.
- Production configuration is in `deploy/systemd/rutracker-torrent-mcp-index.conf`.
  Include the peers extra on each sync. Verify rollout in the root snapshot.
- Original Chromium session and manual stock Firefox are separate. Forum
  access still encounters Cloudflare on this host. See AGENTS/ENV.md for
  recovery. The v1 endpoint at api.rutracker.cc returned error code 1
  (temporarily disabled). The public indexes cover a subset of forum topics.
- Unit and integration checks passed, including Firefox with local fixtures.

## Next

- Watch `index.fallback_search` in the log. Find a replacement for jac.black.
- Monitor index freshness and metadata availability for less popular titles.
- Additional trackers remain deferred.
