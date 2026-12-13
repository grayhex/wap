"""Public labels stay in Russian. Stable ASCII keys keep WAP URLs short."""

import hashlib

GAMES = {
    "action": "Экшен",
    "adventure": "Приключения",
    "arcade": "Аркады",
    "board": "Настольные",
    "fighting": "Драки",
    "gambling": "Азартные",
    "logic": "Логика",
    "online": "Онлайн",
    "puzzle": "Головоломки",
    "quests": "Квесты",
    "racing": "Гонки",
    "rpg": "RPG",
    "shooters": "Стрелялки",
    "simulation": "Симуляторы",
    "sport": "Спорт",
    "strategy": "Стратегии",
    "mods": "Моды",
    "homebrew": "Хоумбрю",
    "adult": "Эротика",
    "other": "Прочее",
}
APPS = {
    "communication": "Связь",
    "messengers": "Мессенджеры",
    "internet": "Интернет",
    "players": "Плееры",
    "media": "Мультимедиа",
    "system": "Системные",
    "fun": "Развлечения",
    "bluetooth": "Bluetooth",
    "archives": "Архиваторы",
    "maps": "Карты и GPS",
    "dictionaries": "Словари и переводчики",
    "emulators": "Эмуляторы",
    "office": "Офис",
    "news": "Новости и погода",
    "books": "Читалки",
    "education": "Учёба",
    "clock": "Часы и будильники",
    "sms": "Сборники SMS",
    "other": "Прочее",
}
PICTURES = {
    "wallpapers": "Обои",
    "funny": "Приколы",
    "photos": "Фото",
    "nature": "Природа",
    "animals": "Животные",
    "cars": "Авто",
    "anime": "Аниме",
    "art": "Рисунки",
    "adult": "Эротика",
    "other": "Прочее",
}
LABELS = GAMES | APPS | PICTURES
SLUGS = {label: slug for slug, label in LABELS.items()}


def slug(name):
    if not name:
        return ""
    return SLUGS.get(name) or "tag-" + hashlib.sha256(name.encode()).hexdigest()[:12]


def resolve(db, cat, key):
    if not key:
        return ""
    if key in LABELS:
        return LABELS[key]
    if key.startswith("tag-"):
        for (name,) in db.execute(
            "select distinct genre from files where cat=?", (cat,)
        ):
            if slug(name) == key:
                return name
    return key


def options(db, cats):
    result = {}
    for c in cats:
        defaults = (
            GAMES if c["layout"] == "games" else {2: APPS, 5: PICTURES}.get(c["id"], {})
        )
        result[c["id"]] = set(defaults.values())
    for cat, name in db.execute(
        "select cat,genre from files group by cat,genre union select cat,name from subcategories"
    ):
        if cat in result:
            result[cat].add(name)
    return {c: sorted(names, key=str.casefold) for c, names in result.items()}


SORTS = {
    "default": "По умолчанию",
    "title": "По названию А–Я",
    "new": "Сначала новые",
    "top": "По скачиваниям",
}
BOOK_SORTS = {k: v for k, v in SORTS.items() if k != "top"} | {
    "author": "По автору А–Я"
}
