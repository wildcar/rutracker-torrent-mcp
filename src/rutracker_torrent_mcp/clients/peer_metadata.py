"""One-shot BEP 9 worker. Stdout carries only bencoded metainfo."""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import time
from ipaddress import ip_network

from .index import ANNOUNCE, BACKUP


def resolve(info_hash: str, directory: str) -> bytes:
    import libtorrent as lt

    if not re.fullmatch("[0-9A-F]{40}", info_hash):
        raise ValueError("Invalid info hash")
    session = lt.session(
        {
            "listen_interfaces": "0.0.0.0:0",
            "enable_lsd": False,
            "announce_to_all_trackers": True,
            "enable_upnp": False,
            "enable_natpmp": False,
            "enable_incoming_tcp": False,
            "enable_incoming_utp": False,
            "max_metadata_size": 4 * 1024 * 1024,
            "connections_limit": 35,
        }
    )
    blocked = lt.ip_filter()
    for prefix in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "224.0.0.0/3",
        "::/0",
    ):
        network = ip_network(prefix)
        blocked.add_rule(str(network.network_address), str(network.broadcast_address), 1)
    session.set_ip_filter(blocked)
    params = lt.parse_magnet_uri(f"magnet:?xt=urn:btih:{info_hash}")
    params.trackers = [BACKUP, ANNOUNCE]
    params.save_path = directory
    flags = lt.torrent_flags
    # upload_mode forbids piece requests. Auto management could reset it.
    params.flags |= flags.upload_mode | flags.default_dont_download
    params.flags &= ~(flags.auto_managed | flags.paused)
    handle = session.add_torrent(params)
    try:
        handle.resume()
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            status = handle.status()
            if status.total_payload_download or not status.upload_mode:
                raise RuntimeError("Unexpected peer transfer mode")
            if status.has_metadata:
                torrent = handle.torrent_file()
                if torrent is None:
                    raise ValueError("Missing metadata")
                info: bytes = torrent.info_section()
                if hashlib.sha1(info).hexdigest().upper() != info_hash:
                    raise ValueError("Mismatched metadata")
                return b"d4:info" + info + b"e"
            time.sleep(0.15)
        return b""
    finally:
        session.remove_torrent(handle)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as workdir:
        sys.stdout.buffer.write(resolve(sys.argv[1], workdir))
