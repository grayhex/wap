"""Real connectionless WSP requests through bearerbox and wapbox."""

import json
import socket
import sqlite3
import sys
from pathlib import Path


def live_paths(db):
    """Only probe objects currently visible to anonymous WAP visitors."""
    paths = []
    public = """ from files f join categories c on c.id=f.cat
        where f.restricted=0 and c.restricted=0 and """
    image = db.execute(
        "select f.id" + public + "f.preview and f.cat=5 order by f.id limit 1"
    ).fetchone()
    if image:
        paths.extend(
            [
                f"/pic/{image[0]}.wbmp",
                f"/pic/{image[0]}.wbmp?ot=715",
                f"/f/{image[0]}?v=w",
            ]
        )
    operator = db.execute("select min(id) from operators").fetchone()[0]
    if operator is not None:
        paths.append(f"/operator/{operator}.wbmp")
    hidden = {r[0] for r in db.execute("select kind from hidden_feeds")}
    for kind in ("weather", "news", "stars", "jokes", "bash"):
        if kind not in hidden:
            paths.append(f"/feeds/{kind}?v=w")
    visible = {r[0] for r in db.execute("select id from categories where restricted=0")}
    if 1 in visible:
        paths.append("/files?v=w&c=1")
    if 4 in visible:
        paths.extend(
            ["/files?v=w&c=4&folder=0", "/search?v=w&c=4", "/folders?v=w&c=4&ext=mid"]
        )
        audio = db.execute(
            "select f.id" + public + "f.cat=4 order by f.id limit 1"
        ).fetchone()
        if audio:
            paths.append(f"/f/{audio[0]}?v=w")
    return paths


def probe(domain, gateway, extra=()):
    paths = [
        "/?v=w",
        "/community?v=w",
        "/static/wap.wbmp",
        "/static/get.wbmp",
        "/search?v=w",
        "/guest?v=w",
        "/books?v=w",
        "/books?v=w&by=author",
        "/books?v=w&by=title",
        "/feeds?v=w",
        "/static/categories/arcade.wbmp",
        "/files?v=w",
        "/chat?v=w",
        "/login?v=w",
        "/journal?v=w",
        "/people?v=w",
        "/tools?v=w",
        "/tools/phones?v=w",
        "/tools/sms?v=w",
        "/tools/logo?v=w",
        *extra,
    ]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(4)
        for tid, path in enumerate(paths, 1):
            url = ("http://" + domain + path).encode()
            if len(url) > 127:
                raise ValueError("Use a shorter domain for this probe")
            image = path.partition("?")[0].endswith(".wbmp")
            accept = b"\x80\xa1" if image else b"\x80\x94"
            sock.sendto(bytes([tid, 64, len(url)]) + url + accept, (gateway, 9200))
            data = sock.recv(8192)
            print(path, len(data), flush=True)
            if data[:3] != bytes([tid, 4, 32]):
                raise AssertionError(
                    f"{path}: expected WSP {tid:02x}0420, got {data[:3].hex()}"
                )
            if image:
                # Decode the WSP uintvar header length before inspecting the WBMP payload.
                length = 0
                pos = 3
                while True:
                    byte = data[pos]
                    length = length * 128 + (byte & 127)
                    pos += 1
                    if byte < 128:
                        break
                body = data[pos + length :]
                assert body[:2] == bytes(2)
                height = 90 if path.endswith("?ot=715") else 54
                assert 0 < body[2] <= 96 and 0 < body[3] <= height
                assert len(body) == 4 + (body[2] + 7) // 8 * body[3]
            else:
                assert b"GPRS club" in data and b"<wml>" not in data
            assert len(data) <= 1400, "WSP reply over 1400 bytes"


if __name__ == "__main__":
    if sys.argv[1] == "--catalog":
        with sqlite3.connect(
            Path(sys.argv[2]).resolve().as_uri() + "?mode=ro", uri=True
        ) as db:
            print(json.dumps(live_paths(db)))
    else:
        probe(
            sys.argv[1],
            sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1",
            json.loads(sys.argv[3]) if len(sys.argv) > 3 else (),
        )
