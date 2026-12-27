# State

## Goal

Resolve RuTracker video searches, topic previews and torrent files without
an operator. Preserve the four MCP tools and numeric topic IDs.

## Now

- 2026-12-27. JacRed Native search and hash-based metadata retrieval tested
  on the bot host with a fresh SQLite DB, no login and no shared page.
  Interstellar 2014, Dune 2021, Breaking Bad, Sintel and Big Buck Bunny
  returned valid files after reopening the DB. The isolated peer worker
  also recovered topic 5955873 with HTTP metadata disabled.
- Production configuration is in `deploy/systemd/rutracker-torrent-mcp-index.conf`.
  Include the peers extra on each sync. Verify rollout in the root snapshot.
- Original Chromium session and manual stock Firefox are separate. Forum
  access still encounters Cloudflare on this host. See AGENTS/ENV.md for
  recovery. The v1 endpoint at api.rutracker.cc returned error code 1
  (temporarily disabled). The public indexes cover a subset of forum topics.
- Unit and integration checks passed, including Firefox with local fixtures.

## Next

- Monitor index freshness and metadata availability for less popular titles.
- Additional trackers remain deferred.
