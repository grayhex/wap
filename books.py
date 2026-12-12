"""Normalise plain text and FictionBook into small, stable reading positions."""

import hashlib
import re
import sqlite3
from pathlib import Path

from defusedxml.ElementTree import ParseError, fromstring


def decode(name, raw):
    title = Path(name).stem
    author = ""
    ext = Path(name).suffix.lower()
    if ext == ".txt":
        try:
            body = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            body = raw.decode("cp1251")
    elif ext == ".fb2":
        root = fromstring(raw, forbid_dtd=True)
        if root.tag.split("}")[-1] != "FictionBook":
            raise ValueError
        info = root.find("{*}description/{*}title-info")
        if info is not None:
            title = info.findtext("{*}book-title") or title
            author = ", ".join(
                " ".join(
                    a.findtext("{*}" + field) or ""
                    for field in ("first-name", "middle-name", "last-name", "nickname")
                )
                for a in info.findall("{*}author")
            )
        body = "\n\n".join(
            "".join(p.itertext())
            for section in root.findall("{*}body")
            for p in section.iter()
            if p.tag.split("}")[-1] in ("p", "v", "subtitle", "text-author")
        )
    else:
        raise ValueError
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body or re.search(r"[\x00-\x08\x0b-\x1f]", body):
        raise ValueError
    return (
        " ".join(title.split())[:70] or "Без названия",
        " ".join(author.split())[:60],
        body,
    )


def chunks(body):
    start = 0
    while start < len(body):
        end = start + 210
        if end < len(body):
            space = max(body.rfind(c, start + 110, end) for c in " \n")
            if space != -1:
                end = space + 1
        yield body[start:end]
        start = end


def publish(db, uploads):
    results = []
    if not 1 <= len(uploads) <= 12:
        return ["Выберите от 1 до 12 книг"]
    for upload in uploads:
        name = upload.filename or ""
        raw = upload.read(4 * 1024**2 + 1)
        if len(raw) > 4 * 1024**2:
            results.append("Слишком большая книга · " + name)
            continue
        try:
            title, author, body = decode(name, raw)
        except (ValueError, ParseError, LookupError, OverflowError):
            results.append("Проверьте файл TXT или FB2 · " + name)
            continue
        try:
            i = db.execute(
                "insert into books(title,author,hash) values(?,?,?)",
                (title, author, hashlib.sha256(body.encode()).hexdigest()),
            ).lastrowid
        except sqlite3.IntegrityError:
            results.append("Дубликат · " + title)
            continue
        db.executemany(
            "insert into pages values(?,?,?)",
            ((i, n, part) for n, part in enumerate(chunks(body))),
        )
        results.append("Добавлена книга · " + title)
    return results
