"""Fixed upstreams only. Run outside the HTTP process with a dedicated cache."""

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


def fetch(url):
    with build_opener(NoRedirect).open(url, timeout=10) as res:
        data = res.read(512001)
        if len(data) > 512000:
            raise ValueError("Размер ленты")
        return data


def plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def parse(kind, raw):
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
        if (
            not title
            or not link.startswith("https://" + urlsplit(SOURCES[kind][2]).netloc + "/")
            or re.search(r"[\s$\\]", link)
        ):
            continue
        description = plain(item.findtext("description"))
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


def cached(kind):
    try:
        return json.loads((CACHE / (kind + ".json")).read_text())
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


def update(kind):
    doc = cached(kind)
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
            items = parse(kind, fetch(SOURCES[kind][2]))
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
    tmp = CACHE / (kind + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False))
    tmp.replace(CACHE / (kind + ".json"))


if __name__ == "__main__":
    import sys

    CACHE.mkdir(parents=True, exist_ok=True)
    while True:
        (CACHE / ".heartbeat").touch()
        for kind in SOURCES:
            update(kind)
        if "--once" in sys.argv:
            break
        time.sleep(1800)
