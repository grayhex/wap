"""Small administrator-only EN → RU jobs shared with the outbound feeds worker."""

import hashlib
import html
import json
import re
import time
from http.client import HTTPException
from urllib.parse import urlencode

from werkzeug.exceptions import BadRequest

ENDPOINT = "https://api.mymemory.translated.net/get?"


def init(db):
    db.execute("""create table if not exists staging.translations(
        id text primary key, source text, result text, error text, created integer)""")


def submit(db, text):
    text = text.strip()
    if not 0 < len(text) <= 3000:
        raise BadRequest("Нужно описание до 3000 символов")
    key = hashlib.sha256(text.encode()).hexdigest()
    now = int(time.time())
    db.execute(
        "delete from staging.translations where created<? or (id=? and error is not null)",
        (now - 86400, key),
    )
    db.execute(
        "insert or ignore into staging.translations(id,source,created) values(?,?,?)",
        (key, text, now),
    )
    return key


def chunks(text):
    # MyMemory limits q to 500 UTF-8 bytes, not 500 characters.
    while text:
        part = text.encode()[:500].decode("utf-8", "ignore")
        if len(part) < len(text):
            stops = [m.end() for m in re.finditer(r"[.!?]\s+|\n+", part)]
            end = (
                stops[-1] if stops and stops[-1] >= len(part) // 2 else part.rfind(" ")
            )
            if end > 0:
                part = part[:end]
        text = text[len(part) :].lstrip()
        if part.strip():
            yield part.strip()


def process(db, fetch):
    row = db.execute(
        "select id,source from staging.translations where source is not null order by created limit 1"
    ).fetchone()
    if not row:
        return
    key, source = row
    result = error = None
    try:
        parts = []
        for chunk in chunks(source):
            url = ENDPOINT + urlencode({"langpair": "en|ru", "q": chunk})
            response = json.loads(fetch(url, 256000))
            if (
                response.get("quotaFinished")
                or str(response.get("responseStatus")) == "429"
            ):
                error = "Лимит MyMemory исчерпан. Попробуйте завтра."
                break
            if str(response["responseStatus"]) != "200":
                raise ValueError
            value = response["responseData"]["translatedText"]
            if not isinstance(value, str) or not value.strip():
                raise ValueError
            parts.append(html.unescape(value.strip()))
        if not error:
            result = " ".join(parts)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        HTTPException,
        RecursionError,
    ):
        error = "Перевод недоступен. Исходный текст сохранён."
    with db:
        db.execute(
            "update staging.translations set source=null,result=?,error=? where id=?",
            (result, error, key),
        )
