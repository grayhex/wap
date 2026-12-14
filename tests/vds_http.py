"""Read-only checks against the VDS loopback listener. Run on the Docker host."""

import http.client


def check(host, path, proto, status, mime=None):
    client = http.client.HTTPConnection("127.0.0.1", 8091, timeout=5)
    try:
        client.request(
            "GET",
            path,
            headers={
                "Host": host,
                "X-Forwarded-Proto": proto,
                "X-Real-IP": "127.0.0.1",
            },
        )
        response = client.getresponse()
        print(host, path, response.status)
        if response.status != status or (
            mime and response.headers.get_content_type() != mime
        ):
            raise SystemExit("Проверьте конфигурацию edge и заголовки Nginx")
        if (
            host == "gprs-club.ru"
            and status == 200
            and "Secure" not in response.getheader("Set-Cookie", "")
        ):
            raise SystemExit("Для веб-сеанса требуется Secure")
    finally:
        client.close()


if __name__ == "__main__":
    check("gprs-club.ru", "/", "https", 200, "text/html")
    check("wap.gprs-club.ru", "/", "http", 200, "application/xhtml+xml")
    check("gprs-club.ru", "/admin", "https", 200, "text/html")
    check("gprs-club.ru", "/admin", "http", 403)
    check("wap.gprs-club.ru", "/?v=w", "http", 200, "text/vnd.wap.wml")
    check("wap.gprs-club.ru", "/?v=x", "http", 200, "application/vnd.wap.xhtml+xml")
    check("wap.gprs-club.ru", "/admin", "https", 403)
    check("wap.gprs-club.ru", "/register", "https", 403)
    check("other.invalid", "/", "https", 403)
