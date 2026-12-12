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
