"""J2ME metadata staging. The network worker never opens the portal DB."""

import html
import json
import os
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from werkzeug.exceptions import BadRequest

import cms
import translations

ROOT = Path(os.getenv("GAME_QUEUE", Path(os.getenv("DATA", "data")) / "queue"))
FIELDS = {
    "facts": "Дата, разработчик и оценка",
    "genre": "Жанр",
    "body": "Описание",
    "images": "Скриншоты",
}
GENRE = {
    "Action": "Экшен",
    "Adventure": "Приключения",
    "Racing / Driving": "Гонки",
    "Role-Playing (RPG)": "RPG",
    "Strategy / tactics": "Стратегии",
    "Puzzle": "Головоломки",
    "Sports": "Спорт",
    "Simulation": "Симуляторы",
    "Arcade": "Аркады",
    "Fighting": "Драки",
}
INCLUDE = {
    "facts": "release_date,developers,moby_score",
    "genre": "genres",
    "body": "description",
    "images": "screenshots",
}


def attach(db):
    ROOT.mkdir(exist_ok=True, parents=True)
    db.execute("attach database ? as staging", (str(ROOT / "moby.sqlite"),))
    translations.init(db)
    db.execute("""create table if not exists staging.jobs(
     file integer primary key, title text, hash text, query text, fields text, replace_old integer,
     state text, result text, token text, created integer)""")
    db.execute("create table if not exists staging.shots(file integer, data blob)")
    db.execute("create index if not exists staging.byfile on shots(file)")


def queue(db, ids, fields, query="", overwrite=False):
    if not fields or not set(fields) <= FIELDS.keys() or not ids:
        raise BadRequest("Выберите игры и поля")
    if query and len(ids) != 1:
        raise BadRequest("Уточнение поиска доступно для одной игры")
    added = 0
    for i in ids:
        f = db.execute(
            "select title,hash from files where id=? and ext='jar'", (i,)
        ).fetchone()
        if not f:
            raise BadRequest("Игра не найдена")
        if (
            not re.fullmatch(r"#[0-9]+", query)
            and db.execute(
                "select 1 from staging.jobs where file=? and state in ('waiting','ready')",
                (i,),
            ).fetchone()
        ):
            continue
        db.execute("delete from staging.shots where file=?", (i,))
        db.execute(
            """insert or replace into staging.jobs values(?,?,?,?,?,?,'waiting','{}',hex(randomblob(16)),?)""",
            (i, *f, query or f[0], json.dumps(fields), int(overwrite), time.time_ns()),
        )
        added += 1
    return added


def summary(db, offset):
    counts = dict(db.execute("select state,count(*) from staging.jobs group by state"))
    rows = db.execute(
        """select j.*, (select group_concat(distinct coalesce(nullif(v.original_name,''),nullif(v.variant,'')||'.jar'))
        from files v where v.ext='jar' and v.cat=f.cat and v.genre=f.genre and fold(v.title)=fold(f.title)
        and publisher(v.info)=publisher(f.info)) filenames
      from staging.jobs j left join files f on f.id=j.file and f.hash=j.hash where state!='waiting'
      order by state='ready' desc,created limit 20 offset ?""",
        (offset,),
    )
    return {
        "counts": counts,
        "done": sum(n for k, n in counts.items() if k != "waiting"),
        "rows": [
            dict(
                dict(row),
                data=json.loads(row["result"]),
                selected=json.loads(row["fields"]),
            )
            for row in rows
        ],
    }


def clear(db, i=None):
    if i:
        db.execute("delete from staging.jobs where file=?", (i,))
    else:
        db.execute("delete from staging.jobs where state in ('empty','error')")
    db.execute(
        "delete from staging.shots where file not in (select file from staging.jobs)"
    )


def publish(db, i=None):
    rows = db.execute(
        """select j.*,f.cat,f.genre,f.info from staging.jobs j join files f on f.id=j.file and f.hash=j.hash and f.title=j.title
        where j.state='ready' and (? is null or j.file=?)""",
        (i, i),
    ).fetchall()
    if not rows:
        raise BadRequest("Нет готовых карточек. Проверьте название и наличие игры.")
    for r in rows:
        data = json.loads(r["result"])
        ids = [
            x[0]
            for x in db.execute(
                """select id from files where cat=? and genre=? and fold(title)=? and publisher(info)=publisher(?) and ext='jar'""",
                (r["cat"], r["genre"], r["title"].casefold(), r["info"]),
            )
        ]
        if not ids:
            continue
        replace = r["replace_old"]
        if data.get("body") and (
            replace
            or data.get("replace_body")
            or not any(
                db.execute("select body from files where id=?", (k,)).fetchone()[0]
                for k in ids
            )
        ):
            db.executemany(
                "update files set body=? where id=?", [(data["body"], k) for k in ids]
            )
        if data.get("genre") and (replace or r["genre"] in ("Прочее", "")):
            db.executemany(
                "update files set genre=? where id=?", [(data["genre"], k) for k in ids]
            )
        if data.get("images") and (
            replace
            or not any(
                db.execute("select 1 from pictures where file=?", (k,)).fetchone()
                for k in ids
            )
        ):
            shots = [
                cms.photo(row[0], 320)
                for row in db.execute(
                    "select data from staging.shots where file=? limit 4", (r["file"],)
                )
            ]
            if shots:
                db.executemany("delete from pictures where file=?", [(k,) for k in ids])
                db.executemany(
                    "insert into pictures(file,data) values(?,?)",
                    [(r["file"], raw) for raw in shots],
                )
        for k in ids:
            old = db.execute(
                "select moby_id,facts from game_info where file=?", (k,)
            ).fetchone()
            facts = dict(data.get("facts", {}))
            if data.get("genres"):
                facts["genres"] = data["genres"]
            if data.get("developers"):
                facts["developers"] = data["developers"]
            if old and old[0] == data["id"]:
                previous = json.loads(old[1])
                facts = previous | facts if replace else facts | previous
            db.execute(
                "insert or replace into game_info values(?,?,?)",
                (k, int(data["id"]), json.dumps(facts)),
            )
        db.execute("delete from staging.shots where file=?", (r["file"],))
        db.execute("delete from staging.jobs where file=?", (r["file"],))
    return len(rows)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, limit):
    with build_opener(NoRedirect()).open(
        Request(url, headers={"User-Agent": "GPRSClub/1.0"}), timeout=15
    ) as r:
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError
        return data


def api(key, path, **params):
    url = (
        "https://api.mobygames.com/v2/"
        + path
        + "?"
        + urlencode(dict(params, api_key=key))
    )
    return json.loads(fetch(url, 4 * 1024**2))


def clean(s):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", str(s or ""))).split())


def norm(s):
    return "".join(
        c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum()
    )


def lookup(key, platform, job):
    query = job["query"]
    explicit = re.fullmatch(r"#([0-9]+)", query)
    selected = json.loads(job["fields"])
    include = ",".join(["game_id,title,platforms", *(INCLUDE[k] for k in selected)])
    search = {"id": explicit[1]} if explicit else {"title": query, "fuzzy": "true"}
    games = api(key, "games", platform=platform, include=include, limit=5, **search)[
        "games"
    ]
    matches = []
    for game in games:
        p = next(
            (
                p
                for p in game.get("platforms", [])
                if str(p.get("platform_id")) == str(platform)
            ),
            None,
        )
        if p is not None:
            matches.append((game, p))
    exact = [
        (g, p)
        for g, p in matches
        if (
            str(g["game_id"]) == explicit[1]
            if explicit
            else norm(query) == norm(g["title"])
        )
    ]
    if len(exact) != 1:
        return (
            "empty",
            {
                "choices": [
                    [int(g["game_id"]), clean(g["title"])[:90]] for g, p in matches
                ]
            },
            [],
        )
    game, p = exact[0]
    out = {"id": int(game["game_id"]), "title": clean(game["title"])[:100]}
    if "facts" in selected:
        names = [
            clean(d.get("company_name") or d.get("name") if isinstance(d, dict) else d)
            for d in game.get("developers") or []
        ]
        out["developers"] = list(dict.fromkeys(n[:100] for n in names if n))[:6]
        out["facts"] = {
            k: v
            for k, v in {
                "date": clean(p.get("release_date") or p.get("first_release_date"))[
                    :10
                ],
                "developer": ", ".join(filter(None, names))[:100],
                "score": clean(game.get("moby_score"))[:6],
            }.items()
            if v
        }
    if "body" in selected:
        out["body"] = clean(game.get("description"))[:3000]
    if "genre" in selected:
        names = [g.get("name") for g in game.get("genres") or []]
        out["genres"] = list(dict.fromkeys(GENRE[n] for n in names if n in GENRE))
        out["genre"] = next(iter(out["genres"]), "")
    shots = []
    if "images" in selected:
        for group in game.get("screenshots") or []:
            if str(group.get("platform_id")) != str(platform):
                continue
            for image in (group.get("images") or [])[:4]:
                url = image.get("image_url") or image.get("thumbnail_url")
                if not url or len(shots) >= 4:
                    continue
                parts = urlsplit(url)
                if parts.scheme != "https" or parts.netloc not in (
                    "cdn.mobygames.com",
                    "www.mobygames.com",
                    "images.mobygames.com",
                ):
                    continue
                try:
                    shots.append(cms.photo(fetch(url, 4 * 1024**2), 320))
                except (ValueError, OSError):
                    continue
        out["images"] = len(shots)
    if not any(out.get(k) for k in selected):
        return "empty", {"message": "Выбранных данных нет"}, []
    return "ready", out, shots


def process(db, key, platform):
    row = db.execute(
        "select * from staging.jobs where state='waiting' order by created limit 1"
    ).fetchone()
    if not row:
        return 3, platform
    try:
        if not platform:
            platforms = api(key, "platforms")["platforms"]
            platform = next(
                int(p["platform_id"])
                for p in platforms
                if norm(p.get("platform_name") or p["name"]) in ("j2me", "javame")
            )
            return 10, platform
        state, result, shots = lookup(key, platform, row)
    except HTTPError as exc:
        if exc.code == 429:
            return 120, platform
        state, result, shots = "error", {"message": f"MobyGames · HTTP {exc.code}"}, []
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        HTTPException,
        StopIteration,
        OverflowError,
        RecursionError,
    ):
        # Never log an exception containing a URL with the API key.
        state, result, shots = (
            "error",
            {"message": "Проверьте сеть и ответ MobyGames"},
            [],
        )
    with db:
        if db.execute(
            "update staging.jobs set state=?,result=? where token=? and state='waiting'",
            (state, json.dumps(result), row["token"]),
        ).rowcount:
            db.executemany(
                "insert into staging.shots values(?,?)",
                [(row["file"], raw) for raw in shots],
            )
    return 10, platform


def worker(config):
    platform = None
    next_lookup = 0
    with closing(sqlite3.connect(":memory:", timeout=15)) as db:
        db.row_factory = sqlite3.Row
        attach(db)
        while True:
            try:
                translations.process(db, fetch)
                if time.monotonic() >= next_lookup:
                    key = config.read_text().strip()
                    delay, platform = (
                        process(db, key, platform) if key else (5, platform)
                    )
                    next_lookup = time.monotonic() + delay
                delay = 2
            except (OSError, sqlite3.Error):
                delay = 10
            time.sleep(delay)
