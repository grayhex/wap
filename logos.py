"""Lossless extraction from the supplied two-times magnified monochrome grid."""

import sys
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from catalog import add

SOURCE = "https://i.redd.it/7ma1go5fe1ca1.jpg"
CHECKSUM = "a58b5a6af9bb2a1b949b0bd84a1a4653c8c30ae177795f08666ba17daf3ab31e"
CATEGORY = "Логотипы оператора"
TOPICS = (
    ["Животные"] * 9
    + ["Транспорт"] * 4
    + ["Символы"] * 3
    + ["Компьютеры"] * 2
    + ["Путешествия", "Страны", "Мистика", "Мистика"]
    + ["Любовь"] * 6
    + [
        "Музыка",
        "Праздники",
        "Глаза",
        "Узоры",
        "Спорт",
        "Спорт",
        "Зодиак",
        "Зодиак",
        "Знаки",
        "Штрихкоды",
        "Надписи",
        "Транспорт",
    ]
)


def extract(source):
    if sha256(source).hexdigest() != CHECKSUM:
        raise ValueError("Ожидался оригинал " + SOURCE)
    pic = Image.open(BytesIO(source)).convert("L")
    if pic.size != (1520, 1440):
        raise ValueError("Размер сетки")
    for row in range(40):
        for col in range(10):
            x = 4 + 152 * col
            y = 4 + 36 * row
            pixels = pic.crop((x, y, x + 144, y + 28)).point(
                lambda n: 255 if n >= 128 else 0, "1"
            )
            small = pixels.resize((72, 14), Image.Resampling.NEAREST)
            if (
                small.resize(pixels.size, Image.Resampling.NEAREST).tobytes()
                != pixels.tobytes()
            ):
                raise ValueError("Нарушена сетка")
            yield row * 10 + col + 1, bytes([0, 0, 72, 14]) + small.tobytes()


def ota(raw):
    # Nokia OTA bitmap uses one for ink. WBMP uses one for white.
    if len(raw) != 130 or raw[:4] != bytes([0, 0, 72, 14]):
        raise ValueError("Ожидался WBMP 72x14")
    return bytes([0, 72, 14, 1]) + bytes(b ^ 255 for b in raw[4:])


def install(db, pairs, archive):
    grouped = defaultdict(list)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        for i, raw in pairs:
            grouped[raw].append(i)
            z.writestr(f"wbmp/{i:03}.wbmp", raw)
            z.writestr(f"ota/{i:03}.otb", ota(raw))
    if len(grouped) != 392:
        raise ValueError("Не все логотипы прочитаны")
    db.execute("insert or ignore into categories(name) values(?)", (CATEGORY,))
    cat = db.execute("select id from categories where name=?", (CATEGORY,)).fetchone()[
        0
    ]
    for raw, ids in reversed(list(grouped.items())):
        numbers = ", ".join(f"{i:03}" for i in ids)
        name = TOPICS[(ids[0] - 1) // 10] + " №" + numbers
        add(
            db,
            cat,
            "logo.wbmp",
            raw,
            name,
            "Логотип оператора. Nokia OTA — растровый файл для программы установки, без кода сети. Источник: "
            + SOURCE,
        )


if __name__ == "__main__":
    from app import connect

    out = BytesIO()
    with connect() as db:
        install(db, extract(sys.stdin.buffer.read(1000000)), out)
    sys.stdout.buffer.write(out.getvalue())


def populate(db):
    from pathlib import Path

    raw = Path("seed/operators.bin").read_bytes()
    if len(raw) != 400 * 126:
        raise ValueError("Повреждён набор логотипов")
    db.execute(
        "create table operators(id integer primary key autoincrement,title text,bitmap blob)"
    )
    db.executemany(
        "insert into operators(title,bitmap) values (?,?)",
        ((TOPICS[i // 10], raw[i * 126 : (i + 1) * 126]) for i in range(400)),
    )
    db.execute(
        "create table sms_codes(hash primary key, phone text, network text, expiry integer)"
    )


def network(code):
    import re

    from werkzeug.exceptions import BadRequest

    if not re.fullmatch("[0-9]{5,6}", code):
        raise BadRequest("Нужен MCC и MNC, например 25001")
    a, b, c, d, e, f = code if len(code) == 6 else code + "F"
    return bytes.fromhex(b + a + f + c + e + d)


def gateway(db):
    import json

    row = db.execute("select value from settings where key='smsbox'").fetchone()
    return (
        json.loads(row[0])
        if row
        else {"enabled": False, "url": "", "username": "", "sender": "", "password": ""}
    )


def configure(db, form):
    import json
    import re
    from urllib.parse import urlsplit

    from werkzeug.exceptions import BadRequest

    old = gateway(db)
    if form.get("clear"):
        db.execute("delete from settings where key='smsbox'")
    else:
        cfg = {
            key: form.get(key, "").strip()
            for key in ("url", "username", "sender", "password")
        }
        for text in cfg.values():
            if not re.fullmatch(r"[!-~]{0,255}", text):
                raise BadRequest(
                    "В настройках SMSBox допустимы только символы ASCII без пробелов"
                )
        if cfg["url"]:
            if not re.fullmatch(
                r"https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?/cgi-bin/sendsms", cfg["url"]
            ):
                raise BadRequest("Проверьте URL SMSBox")
            try:
                _ = urlsplit(cfg["url"]).port
            except ValueError as exc:
                raise BadRequest("Проверьте порт") from exc
        if not cfg["password"] and all(cfg[k] == old[k] for k in ("url", "username")):
            cfg["password"] = old["password"]
        cfg["enabled"] = bool(form.get("enabled"))
        if cfg["enabled"] and not all(cfg[k] for k in ("url", "username", "password")):
            raise BadRequest(
                "Укажите URL, логин и пароль SMSBox. При смене адреса или логина введите пароль заново."
            )
        db.execute(
            "insert or replace into settings values('smsbox',?)", (json.dumps(cfg),)
        )
    db.execute("delete from sms_codes")


def send(cfg, phone, code, wbmp):
    from http.client import HTTPException
    from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

    from werkzeug.exceptions import BadGateway

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    # Nokia Smart Messaging, single 140-octet TP-UD including port addressing.
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Kannel-Username": cfg["username"],
        "X-Kannel-Password": cfg["password"],
        "X-Kannel-To": phone,
        "X-Kannel-Coding": "1",
        "X-Kannel-UDH": "06050415820000",
    }
    if cfg["sender"]:
        headers["X-Kannel-From"] = cfg["sender"]
    data = Request(cfg["url"], network(code) + ota(wbmp), headers)
    try:
        with build_opener(ProxyHandler({}), NoRedirect).open(data, timeout=6) as result:
            if result.status == 202:
                return
    except (OSError, ValueError, HTTPException):
        pass
    raise BadGateway(
        "Не удалось подтвердить приём SMS шлюзом. Проверьте очередь перед повтором."
    )
