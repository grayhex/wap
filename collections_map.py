"""Initial folder labels and filename routing for the supplied collections."""

import json
import re
from pathlib import Path

APPS = {
    int(k): v
    for k, v in json.loads(
        Path(__file__).with_name("applications.json").read_text(encoding="utf-8")
    ).items()
}
THEMES = {
    "Nokia S40 (.nth)": (
        "128x128 (Nokia 6230, 3220, 6020)",
        "128x160 (Nokia 5200, 3110c, 6101)",
        "208x208 (Nokia 6230i, 8800)",
        "240x320 (Nokia 6300, 5310, 6233)",
    ),
    "Nokia Symbian S60 (.sis)": ("S60v2 176x208 (Nokia 6600, 7610, N70)",),
    "Siemens (.sdt)": (
        "130x130 (C65, SL65)",
        "132x176 (CX65, ME65, S65, x70, x75)",
        "132x176 (S75, SL75)",
    ),
    "Sony Ericsson (.thm)": (
        "128x128 (T610, T630, K300, K500)",
        "176x220 (K750, W800, W810, W610)",
        "240x320 (K790, K800, K850, W580, C702)",
    ),
    "Sony Ericsson UIQ (.utz)": ("UIQ3 240x320 (M600, P1i, P990i)",),
}
PLATFORMS = {label.split("(.")[1][:-1]: label for label in THEMES}
PLATFORMS["sisx"] = PLATFORMS["sis"]
FORMATS = {2: {"jar"}, 3: {"sis", "sisx", "zip"}, 6: set(PLATFORMS)}
ROOTS = {
    2: ("java", "java (j2me)", "j2me", "приложения", "программы java"),
    3: ("symbian", "программы symbian"),
    6: ("темы", "themes"),
}
NAMES = {
    cat: {name.casefold(): key for key, files in groups.items() for name in files}
    for cat, groups in APPS.items()
}
ICONS = {
    "Браузеры и интернет": "browser",
    "Видео, музыка и медиа": "multimedia",
    "Видео, музыка и фото": "multimedia",
    "Карты, транспорт и погода": "pin",
    "Карты, GPS и погода": "pin",
    "Книги, чтение и учёба": "reader",
    "Книги, офис и словари": "reader",
    "Мессенджеры и соцсети": "talk",
    "Файлы, Bluetooth и утилиты": "bluetooth",
    "Системные патчи и TLS 1.2": "lock",
    "Утилиты и инструменты": "gear",
    "Файловые менеджеры и облако": "cloud",
    "Эмуляторы": "pad",
    PLATFORMS["nth"]: "s40",
    PLATFORMS["sis"]: "s60",
    PLATFORMS["sdt"]: "siemens",
    PLATFORMS["thm"]: "ericsson",
    PLATFORMS["utz"]: "uiq",
}
RESOLUTION = re.compile(r"(?<!\d)(\d{2,4})\s*[xх×]\s*(\d{2,4})(?!\d)", re.IGNORECASE)


def screen(text):
    match = RESOLUTION.search(text)
    return "x".join(match.groups()) if match else ""


def route(cat, parts, prefix):
    name = parts[-1]
    dirs = parts[:-1]
    if dirs and (
        dirs[0].casefold() in ROOTS.get(cat, ())
        or (cat == 3 and dirs[0].casefold().startswith("symbian (s60"))
    ):
        dirs = dirs[1:]
    if prefix:
        return dirs if dirs[: len(prefix)] == prefix else prefix + dirs
    if cat == 6:
        platform = PLATFORMS[Path(name).suffix[1:].lower()]
        if dirs and dirs[0] in THEMES:
            return dirs
        if dirs and dirs[0].casefold() == platform.split(" (.")[0].casefold():
            dirs = dirs[1:]
        if not dirs:
            size = screen(name)
            choices = [p for p in THEMES[platform] if screen(p) == size]
            if len(choices) == 1:
                dirs = choices
        return [platform, *dirs]
    if cat in APPS:
        if dirs:
            first = re.sub(r"\s+\(\d+\)$", "", dirs[0])
            if first in APPS[cat]:
                dirs[0] = first
        else:
            dirs = [NAMES[cat].get(name.casefold(), "Прочее")]
    return dirs
