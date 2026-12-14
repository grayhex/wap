"""Real connectionless WSP requests through bearerbox and wapbox."""

import socket
import sys


def probe(domain, gateway):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(4)
        for tid, path in enumerate(
            [
                "/?v=w",
                "/community?v=w",
                "/static/wap.wbmp",
                "/static/get.wbmp",
                "/pic/12.wbmp",
                "/pic/12.wbmp?ot=715",
                "/search?v=w",
                "/f/12?v=w",
                "/guest?v=w",
                "/books?v=w",
                "/books?v=w&by=author",
                "/books?v=w&by=title",
                "/feeds?v=w",
                "/feeds/weather?v=w",
                "/feeds/news?v=w",
                "/feeds/stars?v=w",
                "/feeds/jokes?v=w",
                "/feeds/bash?v=w",
                "/files?v=w&c=1",
                "/files?v=w&c=4&folder=0",
                "/f/10?v=w",
                "/search?v=w&c=4",
                "/static/categories/arcade.wbmp",
                "/operator/1.wbmp",
                "/files?v=w",
                "/chat?v=w",
                "/login?v=w",
                "/journal?v=w",
                "/people?v=w",
                "/tools?v=w",
                "/tools/phones?v=w",
                "/tools/sms?v=w",
                "/tools/logo?v=w",
                "/folders?v=w&c=4&ext=mid",
            ],
            1,
        ):
            url = ("http://" + domain + path).encode()
            if len(url) > 127:
                raise ValueError("Use a shorter domain for this probe")
            image = path.partition("?")[0].endswith(".wbmp")
            accept = b"\x80\xa1" if image else b"\x80\x94"
            sock.sendto(bytes([tid, 64, len(url)]) + url + accept, (gateway, 9200))
            data = sock.recv(8192)
            print(path, len(data))
            assert data[:3] == bytes([tid, 4, 32])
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
    probe(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1")
