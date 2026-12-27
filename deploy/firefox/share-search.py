#!/usr/bin/python3
"""Receive a single explicit share from the operator's Firefox extension."""

import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO

LENGTH = struct.Struct("=I")
MAX_BYTES = 256 * 1024


def receive(stream: BinaryIO, target: Path) -> int:
    (size,) = LENGTH.unpack(stream.read(LENGTH.size))
    if not 0 < size <= MAX_BYTES:
        raise ValueError("invalid message size")
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("truncated message")
    page = json.loads(data)
    if not isinstance(page, dict) or set(page) != {"query", "rows"}:
        raise ValueError("invalid page")
    rows = page["rows"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 50:
        raise ValueError("invalid result count")
    required = {"topic_id", "title", "size_bytes", "seeders"}
    allowed = required | {"forum_id", "forum_name", "leechers", "downloads"}
    if not isinstance(page["query"], str) or not page["query"].strip():
        raise ValueError("missing search query")
    for row in rows:
        if not isinstance(row, dict) or not required <= row.keys() <= allowed:
            raise ValueError("invalid result fields")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        try:
            out.write(data)
            out.close()
            os.replace(out.name, target)
        finally:
            Path(out.name).unlink(missing_ok=True)
    return len(rows)


def main() -> None:
    try:
        count = receive(sys.stdin.buffer, Path.home() / "shared-search.json")
    except (OSError, ValueError, struct.error):
        count = 0
    reply = json.dumps({"ok": bool(count), "count": count}).encode()
    sys.stdout.buffer.write(LENGTH.pack(len(reply)) + reply)


if __name__ == "__main__":
    main()
