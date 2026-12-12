"""Real connectionless WSP requests through bearerbox and wapbox."""

import socket
import sys


def probe(domain, gateway):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(4)
        for tid, path in enumerate(
            [
                "/?v=w",
                "/search?v=w",
                "/sites?v=w",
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
            sock.sendto(bytes([tid, 64, len(url)]) + url + b"\x80\x94", (gateway, 9200))
            data = sock.recv(8192)
            print(path, len(data))
            assert (
                data[:3] == bytes([tid, 4, 32])
                and b"Signal" in data
                and b"<wml>" not in data
            )
            assert len(data) <= 1400, "WSP reply over 1400 bytes"


if __name__ == "__main__":
    probe(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1")
