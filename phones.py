"""Model notes and WAP negotiation. Header examples: bevelgacom/WAP-Browser-data."""

import re

from werkzeug.http import parse_accept_header

# Model, WAP browser, display, notable features. Catalogue filters are independent.
NOTES = {
    "Alcatel OT 715": (
        "2002",
        "WAP 1.2.1",
        "Монохромный экран 100×150, GPRS и ИК-порт. Высокий дисплей удобен для чтения. В профиле клуба для графики предусмотрен режим OT 715.",
    ),
    "Siemens ME45": (
        "2001",
        "WAP 1.2.1",
        "Защищённый корпус, GPRS, ИК-порт и диктофон. Экран 101×80. Для страницы с панелями браузера остаётся около 96×54. Выбирайте WML и WBMP.",
    ),
    "Nokia 7110": (
        "1999",
        "WAP 1.1",
        "Первый массовый телефон Nokia с WAP. Крышка выстреливала по кнопке, а ролик Navi Roller прокручивал ссылки. Экран 96×65. Интернет через дозвон CSD, без GPRS.",
    ),
    "Nokia 3510i": (
        "2002",
        "WAP 1.2.1",
        "Цветной экран 96×65, 4096 цветов. В отличие от 3510 поддерживает Java MIDP 1.0. Для сайтов нужен WML, для игр важен малый размер JAR.",
    ),
    "Nokia 3120": (
        "2004",
        "WAP 1.x",
        "Компактная Series 40 с экраном 128×128, GPRS и Java MIDP 1.0. Поддерживает MMS и полифонию. Используйте лёгкие WML-страницы.",
    ),
    "Siemens S55": (
        "2002",
        "WAP 2.0",
        "Экран 101×80 на 256 цветов, Bluetooth и ИК-порт. Подключалась внешняя камера QuickPic. Браузер UP.Browser объявляет поддержку XHTML и WML.",
    ),
    "Sony Ericsson T68i": (
        "2002",
        "WAP 2.0",
        "Экран 101×80, 256 цветов. Один из ранних телефонов с MMS и Bluetooth. Снимки делали внешней камерой CommuniCam. Java нет, для оформления подойдут GIF и мелодии iMelody.",
    ),
    "Motorola RAZR V3": (
        "2004",
        "WAP 2.0",
        "Алюминиевая раскладушка с лазерной гравировкой клавиш. Основной дисплей 176×220, внешний 96×80. Поддерживает GPRS, Java MIDP 2.0 и мелодии MP3.",
    ),
    "Nokia 6230": (
        "2004",
        "WAP 2.0",
        "Series 40 с экраном 128×128, EDGE, Bluetooth и картой MMC. Плеер воспроизводит MP3 и AAC. Не путайте с 6230i, у которой экран 208×208.",
    ),
    "Nokia 5200": (
        "2006",
        "WAP 2.0",
        "Слайдер с музыкальной клавишей и картой microSD. Экран 128×160. У похожей 5300 экран 240×320, поэтому игровые сборки различаются.",
    ),
    "Nokia N70": (
        "2005",
        "WAP 2.0",
        "Смартфон на Symbian 8.1a, S60 2nd Edition. Экран 176×208, камера 2 Мп с задвижкой. Нужны SIS для второго издания S60 или Java MIDP 2.0.",
    ),
    "Nokia 6300": (
        "2007",
        "WAP 2.0",
        "Тонкая Series 40 со стальной крышкой, дисплеем 240×320 на 16 млн цветов и EDGE. Подойдут Java MIDP 2.0, MP3 и видео 3GP.",
    ),
    "Nokia N73": (
        "2006",
        "WAP 2.0",
        "Symbian 9.1 и S60 3rd Edition. Экран 240×320, камера 3,2 Мп с оптикой Carl Zeiss и стереодинамики. Программы для N70 могут не установиться.",
    ),
    "Sony Ericsson K750": (
        "2005",
        "WAP 2.0",
        "Джойстик, камера 2 Мп с автофокусом, Memory Stick Duo и экран 176×220. В Java-играх часто встречается отдельная версия для K750 и W800.",
    ),
    "Sony Ericsson K790": (
        "2006",
        "WAP 2.0",
        "Cyber-shot с ксеноновой вспышкой и камерой 3,2 Мп. Дисплей 240×320, EDGE и NetFront. Близок к K800, но без 3G. Для игр выбирайте портретный QVGA.",
    ),
    "Nokia E72": (
        "2009",
        "WAP 2.0",
        "Смартфон S60 3rd Edition FP2 на Symbian 9.3 с QWERTY, Wi-Fi и GPS. Экран 320×240 горизонтальный. Ищите Java-версии для E71 и E72 либо SISX.",
    ),
    "Nokia 3310": (
        "2000",
        "Без WAP",
        "Монохромный экран 84×48, сменные панели и «Змейка II». Классическая 3310 не имеет браузера. Логотип 72×14 можно передать как Nokia Smart Messaging.",
    ),
}


def negotiate(ua, accept, ot715):
    mime = {k.lower().split(";")[0]: q for k, q in parse_accept_header(accept)}
    if ot715 or re.search(r"me45|nokia[ -]?(?:7110|3510i|3120)(?:/|$)", ua):
        return "w"
    if re.search(r"k790|nokia[ -]?e72", ua):
        return "x"
    wml = max(mime.get(k, 0) for k in ("text/vnd.wap.wml", "application/vnd.wap.wmlc"))
    html = max(
        mime.get(k, 0)
        for k in ("application/vnd.wap.xhtml+xml", "application/xhtml+xml", "text/html")
    )
    return "w" if wml > html else "x"


def browser(ua, accept):
    return not (
        re.search(
            r"nokia|sonyericsson|series60|midp|up\.browser|netfront|sie-|mot-|wap2|alcatel|samsung-sgh",
            ua,
        )
        or "vnd.wap." in accept.lower()
    )
