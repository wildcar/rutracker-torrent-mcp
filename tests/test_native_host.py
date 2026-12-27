import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from rutracker_torrent_mcp.shared_search import shared_search

HOST = Path(__file__).parents[1] / "deploy/firefox/share-search.py"


def test_native_messaging(tmp_path: Path) -> None:
    def send(data: bytes) -> dict[str, object]:
        proc = subprocess.run(
            [sys.executable, str(HOST)],
            input=struct.pack("=I", len(data)) + data,
            capture_output=True,
            env={**os.environ, "HOME": str(tmp_path)},
            check=True,
        )
        size = struct.unpack("=I", proc.stdout[:4])[0]
        assert len(proc.stdout) == size + 4
        return dict(json.loads(proc.stdout[4:]))

    target = tmp_path / "shared-search.json"
    page = {
        "query": "Dune",
        "rows": [{"topic_id": 7, "title": "Dune", "seeders": 2, "size_bytes": 11}],
    }
    assert send(json.dumps(page).encode()) == {"ok": True, "count": 1}
    assert target.stat().st_mode & 0o777 == 0o600
    for bad in (
        b"{}",
        b"invalid",
        b'{"query":"a","rows":[{}]}',
        b'{"query":"b","rows":[{"url":"bad"}]}',
    ):
        assert send(bad)["ok"] is False
    result = shared_search(target, "dune", 0, 10)
    assert result and result.results[0].topic_id == 7
