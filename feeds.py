"""Configurable RSS and fixed weather/horoscope providers. Run outside the HTTP process with a dedicated cache."""

import hashlib
import html
import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from defusedxml.ElementTree import ParseError, fromstring

import cms

log = logging.getLogger(__name__)
SOURCE_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    ParseError,
    HTTPException,
    StopIteration,
    LookupError,
)

CACHE = Path(os.getenv("FEED_DIR", Path(os.getenv("DATA", "data")) / "feeds"))
SOURCES = {
    "weather": ("Погода", "Open-Meteo", "https://open-meteo.com/"),
    "news": ("Новости", "iXBT", "https://www.ixbt.com/export/news/rss.xml"),
    "stars": ("Гороскоп", "Ignio", "https://ignio.com/r/export/utf/xml/daily/com.xml"),
    "bash": ("Башорг · цитаты 18+", "башорг.рф", "https://xn--80abh7bk0c.xn--p1ai/rss"),
    "jokes": ("Анекдоты 18+", "Anekdot.ru", "https://www.anekdot.ru/rss/export_j.xml"),
}
CITIES = {
    "Москва": (55.75, 37.62, "Europe/Moscow"),
    "Санкт-Петербург": (59.94, 30.31, "Europe/Moscow"),
    "Екатеринбург": (56.84, 60.61, "Asia/Yekaterinburg"),
    "Новосибирск": (55.04, 82.93, "Asia/Novosibirsk"),
    "Владивосток": (43.12, 131.89, "Asia/Vladivostok"),
}
SIGNS = dict(
    zip(
        [
            "aries",
            "taurus",
            "gemini",
            "cancer",
            "leo",
            "virgo",
            "libra",
            "scorpio",
            "sagittarius",
            "capricorn",
            "aquarius",
            "pisces",
        ],
        [
            "Овен",
            "Телец",
            "Близнецы",
            "Рак",
            "Лев",
            "Дева",
            "Весы",
            "Скорпион",
            "Стрелец",
            "Козерог",
            "Водолей",
            "Рыбы",
        ],
        strict=True,
    )
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


RSS = ("news", "jokes", "bash")
CONFIG = Path(os.getenv("RSS_CONFIG", Path(os.getenv("DATA", "data")) / "rss.json"))


def settings(db):
    result = {}
    for kind in RSS:
        name, source, url = SOURCES[kind]
        row = db.execute(
            "select value from settings where key=?", ("rss_" + kind,)
        ).fetchone()
        result[kind] = (
            json.loads(row[0])
            if row
            else {
                "name": name,
                "source": source,
                "url": url,
                "limit": 15,
                "minutes": 30,
            }
        )
    return result


def export(db):
    # Feed worker has no access to the application DB or to user content.
    import tempfile

    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False, mode="w") as f:
        json.dump(settings(db), f)
    Path(f.name).replace(CONFIG)
    key = db.execute("select value from settings where key='moby_key'").fetchone()
    with tempfile.NamedTemporaryFile(
        dir=CONFIG.parent, delete=False, mode="w"
    ) as secret:
        secret.write(key[0] if key else "")
    Path(secret.name).replace(CONFIG.with_name("moby.key"))


def validate_url(url):
    u = urlsplit(url)
    if (
        not re.fullmatch(r"https://[a-zA-Z0-9.-]+/[^\s\\#]*", url)
        or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", u.hostname or "")
        or not url.isascii()
    ):
        raise ValueError("Нужен публичный HTTPS URL")
    return u


def fetch_rss(url):
    # Pin a public address for the TCP connection. Keep the hostname for TLS/SNI.
    import ipaddress
    import socket
    from http.client import HTTPSConnection

    u = validate_url(url)
    addresses = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
    for record in addresses:
        ip = ipaddress.ip_address(record[4][0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError("Закрытая сеть")
    ip = addresses[0][4][0]

    class Pinned(HTTPSConnection):
        def connect(self):
            with socket.create_connection((ip, 443), timeout=10) as sock:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)

    conn = Pinned(u.hostname, timeout=10)
    try:
        conn.request(
            "GET",
            u.path + ("?" + u.query if u.query else ""),
            headers={"User-Agent": "GPRS-club/1.0 RSS"},
        )
        with conn.getresponse() as res:
            if res.status != 200:
                raise ValueError(f"HTTP {res.status}")
            data = res.read(512001)
            if len(data) > 512000:
                raise ValueError("Размер ленты")
            return data
    finally:
        conn.close()


def fetch(url):
    with build_opener(NoRedirect).open(url, timeout=10) as res:
        data = res.read(512001)
        if len(data) > 512000:
            raise ValueError("Размер ленты")
        return data


def plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def parse(kind, raw, url=None):
    root = fromstring(raw, forbid_dtd=True)
    if kind == "stars":
        date = root.find("date").attrib["today"]
        return [
            (name, date + " · " + plain(node.text)[:800], "https://ignio.com/")
            for tag, name in SIGNS.items()
            if (node := root.find(tag + "/today")) is not None and node.text
        ]
    items = []
    for item in root.findall("channel/item"):
        title = plain(item.findtext("title"))
        link = item.findtext("link", "").strip()
        if kind == "bash":
            link = link.replace(
                "https://башорг.рф/", "https://xn--80abh7bk0c.xn--p1ai/", 1
            )
        if (
            not title
            or not link.startswith(
                "https://" + urlsplit(url or SOURCES[kind][2]).netloc + "/"
            )
            or re.search(r"[\s$\\]", link)
        ):
            continue
        description = plain(item.findtext("description"))
        if kind == "bash" and description:
            items.append((title[:70], plain(description)[:1400], link))
            continue
        if kind == "news":
            description = plain(item.findtext("{*}encoded")) or description
            media = item.find("enclosure")
            image = media.get("url", "") if media is not None else ""
            if description and description != title:
                items.append(
                    (
                        title[:140],
                        description[:800] + ("…" if len(description) > 800 else ""),
                        link,
                        image,
                    )
                )
            continue
        if description:
            items.append(
                (
                    title[:140],
                    description if len(description) <= 450 else description[:449] + "…",
                    link,
                )
            )
    return items[:15]


def weather(city):
    lat, lon, zone = CITIES[city]
    data = json.loads(
        fetch(
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,weather_code,wind_speed_10m&timezone="
            + zone.replace("/", "%2F")
        )
    )["current"]
    code = data["weather_code"]
    sky = next(
        (
            label
            for limit, label in [
                (0, "ясно"),
                (2, "переменная облачность"),
                (3, "облачно"),
                (48, "туман"),
                (57, "морось"),
                (67, "дождь"),
                (77, "снег"),
                (82, "ливень"),
                (86, "снегопад"),
                (99, "гроза"),
            ]
            if code <= limit
        )
    )
    return (
        city,
        f"{data['time'].replace('T', ' ')} местн. · {data['temperature_2m']:+g} °C, {sky}, ветер {data['wind_speed_10m'] / 3.6:.1f} м/с",
        SOURCES["weather"][2],
    )


def cached(kind, config=None):
    try:
        doc = json.loads((CACHE / (kind + ".json")).read_text())
        if config and doc.get("url", SOURCES[kind][2]) != config["url"]:
            raise FileNotFoundError
        if config:
            doc["items"] = doc["items"][: config["limit"]]
        return doc
    except FileNotFoundError:
        return {"items": [], "updated": "ещё нет данных", "failed": False}


def thumbnail(url):
    if not re.fullmatch(r"https://media\.ixbt\.com/[A-Za-z0-9_./-]+", url):
        return ""
    key = hashlib.sha256(url.encode()).hexdigest()[:32]
    path = CACHE / (key + ".jpg")
    if not path.exists():
        try:
            data = cms.photo(fetch(url.replace("/1600x1200/", "/320x240/")), 240)
            path.write_bytes(data)
        except SOURCE_ERRORS:
            return ""
    return key


def update(kind, config=None):
    doc = cached(kind, config)
    url = config["url"] if config else SOURCES[kind][2]
    try:
        partial = False
        if kind == "weather":
            cities = {row[0]: row for row in doc["items"]}
            for city in CITIES:
                try:
                    cities[city] = weather(city)
                except SOURCE_ERRORS as exc:
                    partial = True
                    log.warning("%s: %s", city, exc)
            items = list(cities.values())
            if partial and items == doc["items"]:
                raise ValueError("Нет свежей погоды")
        else:
            data = fetch_rss(url) if url != SOURCES[kind][2] else fetch(url)
            items = parse(kind, data, url)[: config["limit"] if config else 15]
        if kind == "news":
            items = [(t, b, l, thumbnail(pic)) for t, b, l, pic in items]
            keep = {pic + ".jpg" for _, _, _, pic in items}
            for old in CACHE.glob("*.jpg"):
                if (
                    re.fullmatch("[a-f0-9]{32}.jpg", old.name)
                    and old.name not in keep
                    and old.stat().st_mtime < time.time() - 3600
                ):
                    old.unlink(missing_ok=True)
        if not items:
            raise ValueError("Нет записей")
        doc = {
            "items": items,
            "updated": datetime.now(UTC).strftime("%d.%m %H:%M UTC"),
            "failed": partial,
        }
    except SOURCE_ERRORS as exc:
        log.warning("%s: %s", kind, exc)
        doc["failed"] = True
    doc["url"] = url
    tmp = CACHE / (kind + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False))
    tmp.replace(CACHE / (kind + ".json"))


if __name__ == "__main__":
    import sys

    CACHE.mkdir(parents=True, exist_ok=True)
    if "--once" not in sys.argv:
        import threading

        import moby

        threading.Thread(
            target=moby.worker, args=(CONFIG.with_name("moby.key"),), daemon=True
        ).start()
    schedule = {}
    while True:
        (CACHE / ".heartbeat").touch()
        try:
            configs = json.loads(CONFIG.read_text())
        except FileNotFoundError:
            configs = {}
        for kind in SOURCES:
            config = configs.get(kind)
            last, deadline = schedule.get(kind, (None, 0))
            if config != last or time.monotonic() >= deadline:
                update(kind, config)
                schedule[kind] = (
                    config,
                    time.monotonic() + 60 * (config["minutes"] if config else 30),
                )
        if "--once" in sys.argv:
            break
        time.sleep(30)
