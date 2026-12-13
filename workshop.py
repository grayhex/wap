"""Small server-side phone tools shared by all three templates."""

from io import BytesIO

import qrcode
from PIL import Image, ImageDraw, ImageFont
from werkzeug.exceptions import BadRequest

TOOLS = {
    "logo": "Логотип оператора",
    "sms": "Счётчик SMS",
    "latin": "Транслит",
    "qr": "QR-код",
    "memo": "Заметка с ПК",
    "phones": "Справочник телефонов",
    "share": "Рекомендовать другу",
}
BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
EXTRA = set("^{}\\[~]|€\f")


def sms(text):
    gsm = all(c in BASIC or c in EXTRA for c in text)
    units = [1 + int(c in EXTRA if gsm else ord(c) > 65535) for c in text]
    single, split = (160, 153) if gsm else (70, 67)
    cap = split if sum(units) > single else single
    parts = 1
    free = cap
    for cost in units:
        if free < cost:
            free = cap
            parts += 1
        free -= cost
    return f"{'GSM-7' if gsm else 'Unicode'} · {len(text)} симв. · {parts} SMS. Остаток {free} ед."


LETTERS = dict(
    zip(
        "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
        [
            "a",
            "b",
            "v",
            "g",
            "d",
            "e",
            "yo",
            "zh",
            "z",
            "i",
            "y",
            "k",
            "l",
            "m",
            "n",
            "o",
            "p",
            "r",
            "s",
            "t",
            "u",
            "f",
            "kh",
            "ts",
            "ch",
            "sh",
            "shch",
            "'",
            "y",
            "'",
            "e",
            "yu",
            "ya",
        ],
        strict=True,
    )
)


def latin(text):
    return "".join(
        LETTERS.get(c.lower(), c).capitalize() if c.isupper() else LETTERS.get(c, c)
        for c in text
    )


def draw(kind, text, wap):
    if kind == "logo":
        if len(text) > 12:
            raise BadRequest("До 12 знаков")
        img = Image.new("1", (72, 14), 1)
        pen = ImageDraw.Draw(img)
        for size in range(13, 5, -1):
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
            x, y, r, b = pen.textbbox((0, 0), text, font)
            if r - x <= 72 and b - y <= 14:
                break
        else:
            raise BadRequest("Сократите надпись")
        pen.text(((72 - r - x) // 2, (14 - b - y) // 2), text, fill=0, font=font)
        return img
    if kind != "qr" or len(text.encode()) > 64:
        raise BadRequest("До 64 байт для QR")
    code = qrcode.QRCode(box_size=2 if wap else 4, border=4)
    code.add_data(text)
    return code.make_image().get_image().convert("1")


def encode(img, ext):
    if ext == "wbmp":
        return bytes([0, 0, img.width, img.height]) + img.tobytes()
    data = BytesIO()
    img.save(data, "PNG")
    return data.getvalue()
