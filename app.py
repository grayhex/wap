import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import zipfile
from pathlib import Path
from urllib.parse import urlencode

from flask import (
    Flask,
    Response,
    abort,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
)
from markupsafe import escape
from PIL import Image, ImageOps
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import books
import feeds
import midlet
from catalog import (
    ARTICLES,
    CATS,
    MIME,
    MODELS,
    ROOT,
    SEED,
    SITES,
    add,
    compatible_models,
    metadata,
    refresh_seed_brand,
)
from logos import ota
from uploads import import_files
from workshop import TOOLS, draw, encode, latin, sms

SKINS = {
    "red": "Вишня",
    "blue": "Море",
    "green": "Лето",
    "gray": "Графит",
    "dark": "Ночь",
}
app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_for=1)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=98 * 1024**2,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=bool(os.getenv("DOMAIN")),
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_FORM_PARTS=60,
)
ROOT.mkdir(exist_ok=True, parents=True)


def connect():
    db = sqlite3.connect(ROOT / "signal.db", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    return db


def init():
    with connect() as db:
        db.executescript("""
  pragma journal_mode=wal;
  create table if not exists categories(id integer primary key,name text unique);
  create table if not exists files(id integer primary key autoincrement,cat integer references categories,title,body,hash unique,ext,bytes integer,size,info,models,preview,downloads integer default 0);
  create table if not exists users(id integer primary key,name,login unique,password,blocked default 0);
  create table if not exists posts(id integer primary key autoincrement,author references users,room text,text,created default current_timestamp);
  create index if not exists rooms on posts(room,id);
  create table if not exists tickets(hash primary key,user references users,expiry integer,kind);
  create table if not exists attempts(ip,at);
  create table if not exists articles(id integer primary key autoincrement,tag,title,body);
  create table if not exists books(id integer primary key autoincrement,title text,author text,hash text unique);
  create table if not exists pages(book integer references books on delete cascade,num integer,body text,primary key(book,num)) without rowid;
  create table if not exists favorites(owner integer references users on delete cascade, kind text, target integer, pos integer default 0, unique(owner,kind,target));
  create table if not exists messages(id integer primary key,sender integer references users on delete cascade,recipient integer references users on delete cascade,body text,created default current_timestamp,seen integer default 0);
  create index if not exists inbox on messages(recipient,sender,id);
  create index if not exists outbox on messages(sender,recipient,id);
  create table if not exists settings(key text primary key,value text not null);
  create table if not exists hidden_feeds(kind text primary key);
  create table if not exists links(id integer primary key autoincrement,section,label,href unique);
  """)
        db.execute("begin immediate")
        if not db.execute("pragma user_version").fetchone()[0]:
            db.executemany(
                "insert into categories(name) values(?)", [(c,) for c in CATS]
            )
            for c, f, t, b in SEED:
                add(db, c, f, Path("seed", f).read_bytes(), t, b)
            db.execute("pragma user_version=1")
        if db.execute("pragma user_version").fetchone()[0] < 2:
            db.executemany(
                "insert into articles(tag,title,body) values(?,?,?)", ARTICLES
            )
            for section, links in {
                "WAP-сайты": SITES,
                **json.loads(Path("links.json").read_text()),
            }.items():
                db.executemany(
                    "insert into links(section,label,href) values(?,?,?)",
                    [(section, *row) for row in links],
                )
            db.execute("pragma user_version=2")
        if db.execute("pragma user_version").fetchone()[0] < 3:
            db.execute("alter table users add column bio text default ''")
            db.execute("alter table users add column phone text default ''")
            db.execute("pragma user_version=3")
        if db.execute("pragma user_version").fetchone()[0] < 4:
            db.execute("alter table users add column memo text default ''")
            for label, href in [
                ("SEfan", "https://sefan.ru/"),
                ("Wapinet", "https://wapinet.ru/"),
                ("DimonVideo", "https://dimonvideo.ru/"),
                ("Spaces", "https://spaces.im/"),
            ]:
                db.execute(
                    "insert or ignore into links(section,label,href) values('WAP-сайты',?,?)",
                    (label, href),
                )
            db.execute("pragma user_version=4")
        if db.execute("pragma user_version").fetchone()[0] < 6:
            refresh_seed_brand(db)
            db.execute("pragma user_version=6")
        if db.execute("pragma user_version").fetchone()[0] < 7:
            db.create_function("compatible", 3, compatible_models)
            db.execute("update files set models=compatible(cat,ext,size)")
            db.execute("pragma user_version=7")


init()


def sql(q, *args):
    return g.db.execute(q, args)


def one(q, *args):
    return sql(q, *args).fetchone()


def need(q, *args):
    return one(q, *args) or abort(404)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def url(path="/", **kw):
    params = {"v": g.v}
    if g.v == "x" and request.args.get("skin") in SKINS:
        params["skin"] = request.args["skin"]
    if g.v == "x" and request.args.get("view") == "1":
        params["view"] = "1"
    if g.v != "h" and request.args.get("lite") == "1":
        params["lite"] = 1
    if g.ticket:
        params["s"] = g.ticket
    return path + "?" + urlencode(params | kw)


def jump(path):
    return redirect(url(path), 303)


def value(key, maxlen=80):
    v = request.form.get(key, "").strip()
    if not v or len(v) > maxlen or re.search(r"[\x00-\x08\x0b-\x1f]", v):
        abort(400)
    return v


def ticket(uid, kind, delay):
    code = (
        str(10000000 + secrets.randbelow(90000000))
        if kind == "pin"
        else secrets.token_urlsafe(16)
    )
    sql("delete from tickets where expiry<=?", time.time())
    sql(
        "insert into tickets values(?,?,?,?)",
        digest(code),
        uid,
        time.time() + delay,
        kind,
    )
    return code


@app.before_request
def before():
    if request.endpoint == "static":
        return
    g.db = connect()
    ua = request.user_agent.string.lower()
    g.ot715 = bool(re.search(r"alcatel[ _/-]*(?:one[ _-]*touch|ot)?[ _/-]*715\b", ua))
    g.v = request.args.get("v")
    if g.v not in ["w", "x", "h"]:
        g.v = (
            "w"
            if g.ot715
            or "me45" in ua
            or (
                "k790" not in ua
                and "e72" not in ua
                and "vnd.wap.wml" in request.headers.get("Accept", "")
                and "xhtml" not in request.headers.get("Accept", "")
            )
            else "x"
            if re.search("nokia|sonyericsson|series60|midp|wap2", ua)
            else "h"
        )
    g.safe = request.is_secure or not os.getenv("DOMAIN")
    if (
        not g.safe
        and g.v == "h"
        and request.endpoint in ("download", "preview", "picture", "book_download")
    ):
        g.v = "x"
    if not g.safe and g.v == "h":
        if request.method != "GET":
            abort(403)
        return redirect("https://" + os.environ["DOMAIN"] + request.full_path)
    g.ticket = ""
    uid = session.get("uid") if g.safe and g.v == "h" else None
    if g.v != "h" and request.args.get("s"):
        t = one(
            "select user from tickets where hash=? and kind='session' and expiry>?",
            digest(request.args["s"]),
            time.time(),
        )
        if t:
            uid = t[0]
            g.ticket = request.args["s"]
    g.user = one("select * from users where id=? and not blocked", uid)
    g.unread = (
        one(
            "select count(*) from messages join users on sender=users.id where recipient=? and not seen and not blocked",
            uid,
        )[0]
        if g.user
        else 0
    )
    g.admin = g.safe and g.v == "h" and session.get("admin") and not g.ticket
    g.csrf = g.ticket or (
        session.setdefault("csrf", secrets.token_urlsafe(16)) if g.v == "h" else ""
    )
    if request.method == "POST":
        if request.path != "/admin" or not g.admin:
            request.max_content_length = 128 * 1024
        sql("delete from attempts where at<?", time.time() - 60)
        if (
            one("select count(*) from attempts where ip=?", request.remote_addr)[0]
            >= 30
        ):
            abort(429)
        sql("insert into attempts values(?,?)", request.remote_addr, time.time())
        g.db.commit()
        anonymous_legacy = g.v != "h" and (
            request.path == "/login"
            or (
                request.endpoint == "workshop"
                and request.view_args["slug"] in ("qr", "latin", "sms", "logo")
            )
        )
        if not anonymous_legacy and (not g.csrf or request.form.get("csrf") != g.csrf):
            abort(403)


@app.after_request
def after(r):
    if hasattr(g, "db") and r.status_code < 400:
        g.db.commit()
    r.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "Cache-Control": "private, no-store",
        }
    )
    if request.path.endswith(".wbmp") and r.status_code == 200:
        r.content_type = "image/vnd.wap.wbmp"
    if request.endpoint in ("static", "preview", "picture") and r.status_code == 200:
        r.headers["Cache-Control"] = "public, max-age=86400"
    skin = request.args.get("skin")
    if (
        getattr(g, "v", "") in ("h", "x")
        and request.method == "GET"
        and r.status_code == 200
        and request.endpoint not in ("download", "book_download", "preview", "picture")
    ):
        if skin in SKINS:
            r.set_cookie(
                "gprs_skin",
                skin,
                max_age=31536000,
                secure=request.is_secure,
                httponly=True,
                samesite="Lax",
            )
        elif skin == "auto":
            r.delete_cookie("gprs_skin")
    if getattr(g, "v", "") == "x":
        r.headers["Content-Security-Policy"] += "; style-src 'unsafe-inline'"
    return r


@app.teardown_request
def close(err):
    if hasattr(g, "db"):
        g.db.close()


@app.errorhandler(HTTPException)
def error(e):
    if not hasattr(g, "ticket"):
        return "Ошибка", e.code
    return page(
        "Ошибка " + str(e.code),
        note=e.description
        if e.code == 400 and not e.description[0:1].isascii()
        else {
            403: "Нет доступа",
            404: "Не найдено",
            413: "Слишком большой файл или пакет",
            429: "Слишком часто. Подождите минуту.",
        }.get(e.code, "Проверьте данные"),
    ), e.code


def xml(s):
    s = re.sub("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd]", "?", str(s))
    return escape(s.replace("$", "$$") if g.v == "w" else s)


app.jinja_env.filters["xmltext"] = xml
app.jinja_env.globals.update(
    u=url,
    models=MODELS,
    mimes=MIME,
    web="https://" + os.environ["DOMAIN"] if os.getenv("DOMAIN") else "",
)


def page(title, rows=(), note="", form=None, **data):
    if g.v != "w":
        default = one("select value from settings where key='skin'")
        g.default_skin = default[0] if default and default[0] in SKINS else "red"
        selected = request.args.get("skin", request.cookies.get("gprs_skin"))
        g.skin = selected if selected in SKINS else g.default_skin
        data["skins"] = SKINS
        # Keep the current catalogue/reading position. Never repeat a POST on theme change.
        path = request.path if request.method == "GET" else "/"
        args = (
            {
                k: v
                for k, v in request.args.items()
                if k not in ("skin", "s", "csrf", "v", "path")
            }
            if request.method == "GET"
            else {}
        )
        data["skin_links"] = {k: url(path, **args, skin=k) for k in [*SKINS, "auto"]}

    if g.v == "w" and len(note) > 260:
        p = max(0, request.args.get("part", 0, int))
        start = p * 260
        if start + 260 < len(note):
            rows = [("Дальше", url(request.path, part=p + 1)), *rows]
        note = note[start : start + 260]
    if g.v == "x":
        if request.path == "/tools":
            data["icons"] = [6, 4, 2, 7, 5, 12]
        elif request.path == "/feeds":
            data["icons"] = [
                {"weather": 5, "news": 6, "stars": 7, "jokes": 10}[kind]
                for kind, _, _ in streams()
            ]
        elif request.path == "/files" and not data.get("catalog"):
            data["icons"] = [14] + [
                c["id"] if c["id"] <= 8 else 5
                for c in categories()[offset() : offset() + 16]
            ]
        elif request.path == "/community":
            data["icons"] = [9, 10, 6, 11]
        elif data.get("catalog"):
            data["thumbs"] = {
                url("/f/" + str(f["id"])): f["id"]
                for f in data["files"]
                if f["preview"]
            }
    data["graphics"] = request.args.get("lite") != "1"
    template = {"h": "page.html", "x": "mp.xml", "w": "wap.xml"}[g.v]
    return Response(
        render_template(template, title=title, rows=rows, note=note, form=form, **data),
        content_type={
            "h": "text/html",
            "w": "text/vnd.wap.wml",
            "x": "application/xhtml+xml"
            if request.args.get("view") == "1"
            else "application/vnd.wap.xhtml+xml",
        }[g.v]
        + "; charset=utf-8",
    )


def categories():
    return sql(
        "select categories.*,count(files.id) n from categories left join files on cat=categories.id group by categories.id"
    ).fetchall()


def catrows(cats):
    return [(f"{c['name']} ({c['n']})", url("/files", c=c["id"])) for c in cats]


def room_count(room):
    return one(
        "select count(*) from posts join users on users.id=author where room=? and not blocked",
        room,
    )[0]


def community_menu():
    return [
        ("Форум", url("/forum"), room_count("/forum")),
        ("Чат", url("/chat"), room_count("/chat")),
        ("Гостевая", url("/guest"), room_count("/guest")),
        (
            "Люди",
            url("/people"),
            one("select count(*) from users where not blocked")[0],
        ),
    ]


def counted(menu):
    return [(f"{label} [{n}]", href) for label, href, n in menu]


def streams():
    hidden = {r[0] for r in sql("select kind from hidden_feeds")}
    return [
        (kind, source[0], len(feeds.cached(kind)["items"]))
        for kind, source in feeds.SOURCES.items()
        if kind not in hidden
    ]


@app.get("/")
def home():
    cats = categories()
    total = sum(c["n"] for c in cats)
    counts = {
        table: one("select count(*) from " + table)[0]
        for table in ("articles", "books", "links")
    }
    channels = streams()
    community = community_menu()
    links = [
        (f"Загрузки [{total}]", url("/files")),
        ("Новинки", url("/files", sort="new")),
        ("Поиск", url("/search")),
        (f"Сервисы [{len(TOOLS)}]", url("/tools")),
        (f"Книги [{counts['books']}]", url("/books")),
        (f"Журнал [{counts['articles']}]", url("/journal")),
        (f"Ленты [{sum(c[2] for c in channels)}]", url("/feeds")),
    ]
    if g.v == "w":
        posts = sum(n for _, _, n in community[:3])
        links.append((f"Общение [{posts}]", url("/community")))
    else:
        links.extend(counted(community))
    links.append((f"Сайты [{counts['links']}]", url("/sites")))
    return page(
        "GPRS club",
        links,
        home=True,
        icons=["get", "new", "find", "tools", "book", "news", "feed", "talk", "web"]
        if g.v == "w"
        else [],
        counts=counts,
        channels=channels,
        total=total,
        tools_count=len(TOOLS),
        community=community,
        phone_count=len(MODELS),
        latest=one("select id,title from articles order by id desc limit 1"),
        groups=sql(
            "select min(id) i,section,count(*) n from links where section!='WAP-сайты' group by section order by i limit 4"
        ).fetchall(),
        cats=cats,
    )


def offset():
    return min(10000000, max(0, request.args.get("p", 0, int)))


def more(rows, items, n, params):
    p = offset()
    if p:
        rows.append(("Назад", url(request.path, p=max(0, p - n), **params)))
    if len(items) > n:
        rows.append(("Дальше", url(request.path, p=p + n, **params)))
    return rows


@app.get("/tools")
def tools():
    return page(
        f"Мастерская [{len(TOOLS)}]",
        [(title, url("/tools/" + slug)) for slug, title in TOOLS.items()],
    )


@app.route("/tools/<slug>", methods=["GET", "POST"])
def workshop(slug):
    if slug not in TOOLS:
        abort(404)
    title = TOOLS[slug]
    back = [("Все сервисы", url("/tools"))]
    if slug == "phones":
        models = list(MODELS.items())[offset() :]
        limit = 5 if g.v == "w" else len(MODELS)
        rows = [
            (name + " · " + data[0], url("/files", model=name))
            for name, data in models[:limit]
        ]
        return page(title, more(rows, models, limit, {}) + back)
    if slug == "memo" and not g.user:
        return page(
            title,
            [("Войти", url("/login"))] + back,
            "Сохраните текст в веб-профиле, затем откройте его на телефоне. Не храните пароли.",
        )
    caps = {
        "logo": 12,
        "qr": 64,
        "sms": 320,
        "latin": 60 if g.v == "w" else 320,
        "memo": 160,
    }
    hints = {
        "logo": "Пишите по-русски или латиницей. До 12 знаков.",
        "qr": "До 64 байт. Изображение содержит текст целиком.",
        "sms": "Подсчёт по GSM-7 или Unicode, без отправки.",
        "latin": "Кириллица в латиницу.",
        "memo": "Для вашего профиля. При HTTP возможен перехват.",
    }
    labels = {"logo": "Надпись", "qr": "Текст или адрес", "memo": "Новая заметка"}
    form = (
        "Сохранить" if slug == "memo" else "Готово",
        [("text", labels.get(slug, "Текст"))],
        request.path,
    )
    result = hints[slug]
    preview = None
    if request.method == "POST":
        msg = (
            request.form.get("text", "") if slug == "sms" else value("text", caps[slug])
        )
        if not 0 < len(msg) <= caps[slug]:
            abort(400)
        if slug == "memo":
            sql("update users set memo=? where id=?", msg, g.user["id"])
            return jump(request.path)
        if slug == "sms":
            result = sms(msg)
        elif slug == "latin":
            result = latin(msg)
        else:
            if not msg.isprintable():
                abort(400)
            draw(slug, msg, g.v == "w")

            # Encode the short, public label without carrying an account token.
            def image_url(ext):
                return (
                    "/render/"
                    + slug
                    + "."
                    + ext
                    + "?"
                    + urlencode({"text": msg, "v": g.v})
                )

            preview = image_url("wbmp" if g.v == "w" else "png")
            back.insert(0, ("Скачать PNG", image_url("png")))
            if slug == "logo":
                back[:0] = [
                    ("WBMP 72x14", image_url("wbmp")),
                    ("Nokia OTA", image_url("otb")),
                ]
            result = "Готово"
    elif slug == "memo" and g.user["memo"]:
        result = g.user["memo"]
        back.insert(0, ("Стереть", url("/clear-note")))
    return page(title, back, result, form, generated=preview, limit=caps[slug])


@app.route("/clear-note", methods=["GET", "POST"])
def clear_note():
    if not g.user:
        abort(403)
    if request.method == "POST":
        sql("update users set memo='' where id=?", g.user["id"])
        return jump("/tools/memo")
    return page(
        "Стереть заметку?",
        [("Отмена", url("/tools/memo"))],
        form=("Стереть", [], request.path),
    )


@app.get("/render/<kind>.<ext>")
def render_tool(kind, ext):
    text = request.args.get("text", "")
    if not text or len(text) > 64 or not text.isprintable():
        abort(400)
    if ext not in ("wbmp", "png") and not (kind == "logo" and ext == "otb"):
        abort(404)
    img = draw(kind, text, ext != "png")
    if ext == "otb":
        return Response(
            ota(encode(img, "wbmp")),
            content_type="image/vnd.nokia.ota-bitmap",
            headers={"Content-Disposition": "attachment; filename=logo.otb"},
        )
    return Response(encode(img, ext), content_type=MIME[ext])


@app.get("/search")
def search():
    key = request.args.get("by")
    if key in ("ext", "size"):
        column = {"ext": "ext", "size": "size"}[key]
        items = sql(
            f"select distinct {column} from files where {column}!='' order by {column}"
        ).fetchall()
        choices = [item[0] for item in items]
        if key == "ext" and "jar" in choices:
            choices.append("jad")
        n = 6 if g.v == "w" else 16
        rows = [
            (v.upper() if key == "ext" else v, url("/files", **{key: v}))
            for v in choices[offset() : offset() + n]
        ]
        return page(
            "Формат" if key == "ext" else "Экран",
            more(rows, choices[offset() :], n, {"by": key})
            + [("К поиску", url("/search"))],
            picker=True,
        )
    return page(
        "Поиск",
        [
            ("По телефону", url("/tools/phones")),
            ("По формату", url("/search", by="ext")),
            ("По экрану", url("/search", by="size")),
        ],
        form=("Найти", [("q", "Файл")], "/files"),
        limit=32,
    )


def initial(title):
    # Cyrillic and Latin are separate even where letters look alike.
    text = re.sub(r"^\s*\d{1,3}\s*[-._)]\s*", "", title).strip()
    first = text[:1].upper()
    if first.isdecimal():
        return "0-9"
    return first if re.fullmatch("[А-ЯЁA-Z]", first) else "#"


@app.get("/folders")
def folders():
    c = request.args.get("c", type=int)
    ext = request.args.get("ext", "")
    title = need("select name from categories where id=?", c)[0]
    rows = []
    if not ext:
        for item in sql(
            "select ext,count(*) n from files where cat=? group by ext order by ext", c
        ):
            rows.append(
                (
                    ("MIDI" if item["ext"] == "mid" else item["ext"].upper())
                    + " ["
                    + str(item["n"])
                    + "]",
                    url("/folders", c=c, ext=item["ext"]),
                )
            )
    else:
        g.db.create_function("initial", 1, initial)
        title += " / " + ("MIDI" if ext == "mid" else ext.upper())
        for item in sql(
            "select initial(title) letter,count(*) n from files where cat=? and ext=? group by letter order by letter",
            c,
            ext,
        ):
            rows.append(
                (
                    item["letter"] + " [" + str(item["n"]) + "]",
                    url("/files", c=c, ext=ext, letter=item["letter"]),
                )
            )
    n = 6 if g.v == "w" else 70
    links = more(
        rows[offset() : offset() + n], rows[offset() :], n, {"c": c, "ext": ext}
    )
    if ext:
        links.append(("К форматам", url("/folders", c=c)))
    links.append(("Все файлы раздела", url("/files", c=c)))
    return page(title, links, alphabet=bool(ext))


@app.get("/files")
def files():
    args = {
        k: request.args[k].strip()[:48]
        for k in ("q", "c", "model", "size", "ext", "letter", "sort")
        if request.args.get(k, "").strip()
    }
    cats = categories()
    if (
        not args
        and g.v != "h"
        and "all" not in request.args
        and ("p" not in request.args or "menu" in request.args)
    ):
        n = 5 if g.v == "w" else 16
        return page(
            "Загрузки",
            more(
                [
                    (
                        f"Все файлы [{sum(c['n'] for c in cats)}]",
                        url("/files", all=1),
                    ),
                    *catrows(cats[offset() : offset() + n]),
                ],
                cats[offset() :],
                n,
                {"menu": 1},
            ),
        )
    cond = []
    vals = []
    if args.get("ext", "").lower() == "jad":
        args["ext"] = "jar"
    if args.get("ext", "").lower() == "otb":
        args.update(ext="wbmp", size="72x14")
    g.db.create_function("initial", 1, initial)
    for k, v in args.items():
        if k == "sort":
            continue
        if k == "letter":
            cond.append("initial(title)=?")
            vals.append(v.upper())
        elif k in ["q", "model"]:
            cond.append(
                "instr(fold("
                + ("title||' '||info||' '||body" if k == "q" else "models")
                + "),?)"
            )
            vals.append(v.casefold())
        else:
            cond.append(("cat" if k == "c" else k) + "=?")
            vals.append(v.lower().replace("х", "x").replace("×", "x"))
    g.db.create_function("fold", 1, str.casefold)
    n = 4 if g.v == "w" else 12
    ordering = "(size='72x14'), id desc"
    if "letter" in args:
        ordering = "fold(title),id"
    elif args.get("sort") == "new":
        ordering = "id desc"
    elif args.get("sort") == "top":
        cond.append("downloads>0")
        ordering = "downloads desc,id desc"
    items = sql(
        "select * from files where "
        + (" and ".join(cond) or "1")
        + " order by "
        + ordering
        + " limit ? offset ?",
        *vals,
        n + 1,
        offset(),
    ).fetchall()
    title = next((c["name"] for c in cats if str(c["id"]) == args.get("c")), "Загрузки")
    title = {"top": "Чаще скачивают", "new": "Новые файлы"}.get(args.get("sort"), title)
    folder_url = None
    if "c" in args:
        folder_url = url("/folders", c=args["c"], ext=args.get("ext", ""))
        if "letter" in args:
            title += " / " + args.get("ext", "").upper() + " / " + args["letter"]
    rows = (
        []
        if g.v == "h"
        else [
            (f["title"][:36] + " " + f["ext"], url("/f/" + str(f["id"])))
            for f in items[:n]
        ]
    )
    if folder_url and g.v != "h":
        rows.insert(0, ("Папки А–Я", folder_url))
    total = one(
        "select count(*) from files where " + (" and ".join(cond) or "1"), *vals
    )[0]
    return page(
        f"{title} [{total}]",
        more(rows, items, n, args or {"all": 1}),
        "" if items else "Ничего не найдено",
        catalog=True,
        folder_url=folder_url,
        logo_grid=bool(items) and all(f["size"] == "72x14" for f in items[:n]),
        cats=cats,
        files=items[:n],
        args=args,
    )


@app.get("/f/<int:i>")
def detail(i):
    f = need("select * from files where id=?", i)
    links = [("Скачать " + f["ext"].upper(), "/d/" + str(i) + "." + f["ext"])]
    if f["ext"] == "jar":
        links.append(("Установить JAD", "/d/" + str(i) + ".jad"))
    if f["ext"] == "wbmp" and f["size"] == "72x14":
        links.append(("Nokia OTA · OTB", "/d/" + str(i) + ".otb"))
    if f["ext"] == "wbmp":
        links.append(("На весь экран", url("/mono/" + str(i))))
    elif f["preview"] and g.v == "w":
        if g.ot715:
            links.append(("WBMP для OT 715", f"/pic/{i}.wbmp?ot=715"))
        else:
            links.append(("WBMP для ME45", f"/pic/{i}.wbmp"))
    links += star_link("file", i)
    return page(
        f["title"],
        links,
        " · ".join(
            filter(
                None,
                [
                    f["body"],
                    str(f["bytes"]) + " Б",
                    f["size"],
                    f["info"],
                    "Вероятно подходит: "
                    + (f["models"].replace(";", ", ") or "нет данных"),
                ],
            )
        ),
        file=f,
    )


@app.get("/mono/<int:i>")
def mono(i):
    need("select id from files where id=? and ext='wbmp'", i)
    return page("WBMP", [("К файлу", url("/f/" + str(i)))], mono=i)


@app.get("/pic/<int:i>.wbmp")
def picture(i):
    f = need("select hash,ext from files where id=? and preview", i)
    height = 90 if request.args.get("ot") == "715" else 54
    if f["ext"] == "wbmp":
        raw = (ROOT / f["hash"]).read_bytes()
        if raw[2] <= 96 and raw[3] <= height:
            return Response(raw, content_type=MIME["wbmp"])
    with Image.open(ROOT / (f["hash"] + ".png")) as img:
        img.thumbnail((96, height), Image.Resampling.LANCZOS)
        # One clean contour is easier to distinguish on a small LCD than scattered dots.
        mono = ImageOps.autocontrast(img.convert("L"), cutoff=2).convert(
            "1", dither=Image.Dither.NONE
        )
        return Response(encode(mono, "wbmp"), content_type=MIME["wbmp"])


@app.get("/preview/<int:i>")
def preview(i):
    f = need("select hash from files where id=? and preview", i)
    return send_file((ROOT / (f[0] + ".png")).resolve(), mimetype="image/png")


@app.get("/d/<int:i>.<ext>")
def download(i, ext):
    f = need("select * from files where id=?", i)
    path = (ROOT / f["hash"]).resolve()
    if ext == "otb" and f["ext"] == "wbmp" and f["size"] == "72x14":
        return Response(
            ota(path.read_bytes()),
            content_type="image/vnd.nokia.ota-bitmap",
            headers={"Content-Disposition": f'attachment; filename="logo-{i}.otb"'},
        )
    if ext == "jad" and f["ext"] == "jar":
        with zipfile.ZipFile(path) as z:
            fields = metadata(z.read("META-INF/MANIFEST.MF"))
        s = "".join(
            k + ": " + fields[k.lower()] + "\r\n"
            for k in [
                "MIDlet-Name",
                "MIDlet-Vendor",
                "MIDlet-Version",
                "MIDlet-1",
                "MicroEdition-Configuration",
                "MicroEdition-Profile",
            ]
            if k.lower() in fields
        )
        return Response(
            s + f"MIDlet-Jar-URL: {i}.jar\r\nMIDlet-Jar-Size: {f['bytes']}\r\n",
            content_type=MIME[ext],
        )
    if ext != f["ext"]:
        abort(404)
    if request.method == "GET":
        sql("update files set downloads=downloads+1 where id=?", i)
    return send_file(
        path,
        mimetype=MIME[ext],
        download_name=(
            re.sub(r"[^\w .-]", "_", f["title"])[:50] + "." + ext
            if ext in ("mid", "mp3", "mmf", "3gp")
            else f"gprs-club-{i}." + ext
        ),
        as_attachment=ext != "wbmp",
    )


@app.get("/journal")
def journal():
    n = 4 if g.v == "w" else 12
    items = sql(
        "select id,title from articles order by id desc limit ? offset ?",
        n + 1,
        offset(),
    ).fetchall()
    return page(
        f"Журнал [{one('select count(*) from articles')[0]}]",
        more(
            [(a["title"], url("/read/" + str(a["id"]))) for a in items[:n]],
            items,
            n,
            {},
        ),
    )


@app.get("/read/<int:i>")
def read(i):
    a = need("select * from articles where id=?", i)
    return page(a["title"], star_link("article", i), note=a["body"])


@app.get("/sites")
def sites():
    groups = sql(
        "select min(id) i,section,count(*) n from links group by section order by i"
    ).fetchall()
    i = request.args.get("group", type=int)
    n = 4 if g.v == "w" else 20
    if i is None:
        rows = [
            (a["section"] + " (" + str(a["n"]) + ")", url("/sites", group=a["i"]))
            for a in groups[offset() : offset() + n]
        ]
        return page(
            f"Каталог ссылок [{sum(a['n'] for a in groups)}]",
            more(rows, groups[offset() :], n, {}),
            "Программы у авторов. Для HTTPS на старом телефоне откройте ссылку с ПК. Сборку и лицензию сверяйте у источника.",
        )
    label = need("select section from links where id=?", i)[0]
    items = sql(
        "select label,href from links where section=? order by id limit ? offset ?",
        label,
        n + 1,
        offset(),
    ).fetchall()
    rows = more(items[:n], items, n, {"group": i})
    n = one("select count(*) from links where section=?", label)[0]
    return page(
        f"{label} [{n}]", rows + [("К разделам", url("/sites"))], "Внешние ссылки"
    )


@app.route("/login", methods=["GET", "POST"])
@app.route("/register", methods=["GET", "POST"])
def login():
    reg = request.path == "/register"
    if g.v != "h":
        if reg:
            abort(403)
        if request.method == "POST":
            t = sql(
                "delete from tickets where hash=? and kind='pin' and expiry>? returning user",
                digest(value("pin")),
                time.time(),
            ).fetchone()
            if not t:
                abort(403)
            g.ticket = ticket(t[0], "session", 1800)
            return page("Вход выполнен", [("Продолжить", url())])
        return page(
            "Вход",
            rows=[
                ("Регистрация (HTTPS)", app.jinja_env.globals["web"] + "/register?v=h")
            ],
            note="Разовый код в кабинете на ПК. HTTP открыт. Сеанс 30 мин.",
            form=("Войти", [("pin", "Код")], "/login"),
        )
    if request.method == "POST":
        name = value("name", 24)
        pw = value("pw", 128)
        if reg:
            if not re.fullmatch(r"[\w-]{2,24}", name) or len(pw) < 8:
                abort(400, "Ник от 2 букв или цифр, пароль от 8 символов")
            try:
                uid = sql(
                    "insert into users(name,login,password) values(?,?,?)",
                    name,
                    name.casefold(),
                    generate_password_hash(pw),
                ).lastrowid
            except sqlite3.IntegrityError:
                abort(400, "Ник занят")
        else:
            user = one(
                "select * from users where login=? and not blocked", name.casefold()
            )
            if not user or not check_password_hash(user["password"], pw):
                abort(403)
            uid = user["id"]
        session.clear()
        session["uid"] = uid
        return jump("/user/" + str(uid))
    return page(
        "Регистрация" if reg else "Вход",
        [] if reg else [("Создать профиль", url("/register"))],
        form=(
            "Зарегистрироваться" if reg else "Войти",
            [("name", "Ник"), ("pw", "Пароль от 8 символов")],
            request.path,
        ),
    )


@app.post("/logout")
def logout():
    if g.ticket:
        sql("delete from tickets where hash=?", digest(g.ticket))
        g.ticket = ""
    else:
        session.clear()
    return jump("/")


@app.post("/pin")
def pin():
    if not g.user or g.v != "h":
        abort(403)
    return page(
        "Код для телефона",
        note=ticket(g.user["id"], "pin", 300)
        + " · действует 5 минут, один вход. При HTTP возможен перехват.",
    )


@app.post("/profile")
def profile():
    if not g.user or g.v != "h":
        abort(403)
    phone = request.form.get("phone", "")
    if phone and phone not in MODELS:
        abort(400)
    sql(
        "update users set bio=?, phone=? where id=?",
        request.form.get("bio", "").strip()[:80],
        phone,
        g.user["id"],
    )
    return jump("/user/" + str(g.user["id"]))


@app.get("/people")
def people():
    people = sql(
        "select id,name from users where not blocked order by id desc limit 7 offset ?",
        offset(),
    ).fetchall()
    return page(
        f"Люди [{one('select count(*) from users where not blocked')[0]}]",
        more(
            [(u["name"], url("/user/" + str(u["id"]))) for u in people[:6]],
            people,
            6,
            {},
        ),
        "" if people else "Пока нет участников",
    )


@app.get("/community")
def community():
    return page(
        "Общение", counted(community_menu()), icons=["talk", "talk", "book", "users"]
    )


@app.route("/guest", methods=["GET", "POST"])
@app.route("/forum", methods=["GET", "POST"])
@app.route("/chat", methods=["GET", "POST"])
@app.route("/topic/<int:i>", methods=["GET", "POST"])
@app.route("/user/<int:i>", methods=["GET", "POST"])
def board(i=None):
    room = request.path
    own = False
    intro = ""
    title = {"/forum": "Форум", "/chat": "Чат", "/guest": "Гостевая клуба"}.get(room)
    if room.startswith("/topic"):
        title = need(
            "select text from posts join users on users.id=author where not blocked and posts.id=? and room='/forum'",
            i,
        )[0]
    if room.startswith("/user"):
        person = need("select name,bio,phone from users where id=? and not blocked", i)
        title = person["name"] + " · Гостевая"
        intro = " · ".join(filter(None, [person["phone"], person["bio"]]))
        own = g.user and i == g.user["id"]
    if request.method == "POST":
        if not g.user:
            abort(403)
        body = value("msg", 48 if room == "/forum" else 120)
        sql(
            "insert into posts(room,author,text) values(?,?,?)",
            room,
            g.user["id"],
            body,
        )
        return jump(room)
    n = 1 if g.v == "w" else 10
    posts = sql(
        "select posts.*,users.name from posts join users on author=users.id where room=? and not blocked order by posts.id desc limit ? offset ?",
        room,
        n + 1,
        offset(),
    ).fetchall()
    rows = []
    if own:
        rows.append(("Мой кабинет", url("/account")))
    elif g.user and room.startswith("/user"):
        rows.append(("Личное сообщение", url("/mail/" + str(i))))
    for p in posts[:n]:
        target = (
            "/topic/" + str(p["id"])
            if room == "/forum"
            else "/user/" + str(p["author"])
        )
        rows.append(
            (
                p["name"]
                + " · "
                + p["created"][5:16]
                + " — "
                + p["text"]
                + (f" [{room_count(target)}]" if room == "/forum" else ""),
                url(target),
            )
        )
    form = (
        (
            "Создать тему" if room == "/forum" else "Отправить",
            [("msg", "Тема" if room == "/forum" else "Сообщение")],
            room,
        )
        if g.user
        else None
    )
    if not form:
        rows.append(("Войти, чтобы писать", url("/login")))
    if room == "/chat":
        rows.append(("Обновить", url(room)))
    return page(
        f"{title} [{room_count(room)}]",
        more(rows, posts, n, {}),
        intro or ("" if posts else "Пока нет записей"),
        form,
        own=own,
    )


@app.get("/feeds")
def feed_menu():
    return page(
        "Ленты",
        [(f"{name} [{n}]", url("/feeds/" + kind)) for kind, name, n in streams()],
    )


@app.get("/feeds/<kind>")
@app.get("/feeds/<kind>/<int:i>")
def feed(kind, i=None):
    if kind not in feeds.SOURCES or one(
        "select 1 from hidden_feeds where kind=?", kind
    ):
        abort(404)
    name, source, _ = feeds.SOURCES[kind]
    doc = feeds.cached(kind)
    items = doc["items"]
    path = "/feeds/" + kind
    if i is not None:
        if i >= len(items):
            abort(404)
        title, body, link = items[i]
        rows = [(source, link), (name, url(path))]
        if i + 1 < len(items):
            rows.insert(0, ("Следующая запись", url(path + "/" + str(i + 1))))
        return page(title[:70], rows, body)
    n = 3 if g.v == "w" else 15
    rows = [
        (t[:68] if g.v == "w" else t, url(path + "/" + str(j)))
        for j, (t, *_) in enumerate(items[offset() : offset() + n], offset())
    ]
    status = " · архив" if doc["failed"] else ""
    return page(
        f"{name} [{len(items)}]",
        more(rows, items[offset() :], n, {}) + [("Все ленты", url("/feeds"))],
        source + " · " + doc["updated"] + status,
    )


def member():
    if not g.user:
        abort(403)
    return g.user["id"]


TARGETS = {
    "book": ("books", "/book/"),
    "file": ("files", "/f/"),
    "article": ("articles", "/read/"),
}


def star_link(kind, i):
    if not g.user:
        return []
    saved = one(
        "select 1 from favorites where owner=? and kind=? and target=?",
        member(),
        kind,
        i,
    )
    return [("Из избранного" if saved else "В избранное", url(f"/star/{kind}/{i}"))]


@app.route("/star/<kind>/<int:i>", methods=["GET", "POST"])
def star(kind, i):
    uid = member()
    if kind not in TARGETS:
        abort(404)
    table, path = TARGETS[kind]
    title = need("select title from " + table + " where id=?", i)[0]
    args = (uid, kind, i)
    if request.method == "POST":
        if not sql(
            "delete from favorites where owner=? and kind=? and target=?", *args
        ).rowcount:
            sql("insert into favorites(owner,kind,target) values(?,?,?)", *args)
        return jump("/favorites")
    return page(
        "Избранное",
        [("Назад", url(path + str(i)))],
        title,
        (star_link(kind, i)[0][0], [], request.path),
    )


@app.get("/account")
def account():
    uid = member()
    n = one("select count(*) from favorites where owner=?", uid)[0]
    total = one(
        "select count(*) from messages where sender=? or recipient=?", uid, uid
    )[0]
    return page(
        "Мой кабинет",
        [
            (f"Письма [{total}] +{g.unread}", url("/mail")),
            (f"Избранное [{n}]", url("/favorites")),
            (
                f"Моя гостевая [{room_count('/user/' + str(uid))}]",
                url("/user/" + str(uid)),
            ),
            ("Заметка", url("/tools/memo")),
            ("Участники", url("/people")),
        ],
        g.user["name"],
        own=True,
    )


@app.get("/favorites")
def favorites():
    uid = member()
    n = 4 if g.v == "w" else 20
    saved = sql(
        "select kind,target,pos from favorites where owner=? order by rowid desc limit ? offset ?",
        uid,
        n + 1,
        offset(),
    ).fetchall()
    rows = []
    for kind, i, pos in saved[:n]:
        table, path = TARGETS[kind]
        title = need("select title from " + table + " where id=?", i)[0]
        rows.append((title[:55], url(path + str(i), **({"pos": pos} if pos else {}))))
    return page(
        "Избранное",
        more(rows, saved, n, {}) + [("Кабинет", url("/account"))],
        "" if saved else "Добавляйте книги, статьи и файлы со страницы материала.",
    )


@app.get("/mail")
def mail():
    uid = member()
    n = 4 if g.v == "w" else 15
    contacts = sql(
        """
        select users.id,name,count(*) total,sum(recipient=? and not seen) unread
        from messages join users on users.id=case when sender=? then recipient else sender end
        where (sender=? or recipient=?) and not blocked group by users.id
        order by max(messages.id) desc limit ? offset ?
    """,
        uid,
        uid,
        uid,
        uid,
        n + 1,
        offset(),
    ).fetchall()
    rows = [
        (f"{name} [{total}] +{unread}", url("/mail/" + str(i)))
        for i, name, total, unread in contacts[:n]
    ]
    return page(
        f"Письма · новых {g.unread}",
        more(rows, contacts, n, {})
        + [("Написать участнику", url("/people")), ("Кабинет", url("/account"))],
        "" if contacts else "Писем пока нет",
    )


@app.route("/mail/<int:i>", methods=["GET", "POST"])
def conversation(i):
    uid = member()
    if i == uid:
        abort(400)
    name = need("select name from users where id=? and not blocked", i)[0]
    if request.method == "POST":
        sql(
            "insert into messages(sender,recipient,body) values(?,?,?)",
            uid,
            i,
            value("msg", 120),
        )
        return jump(request.path)
    n = 1 if g.v == "w" else 10
    messages = sql(
        """select id,sender,body,created,seen from messages
        where (sender=? and recipient=?) or (sender=? and recipient=?)
        order by id desc limit ? offset ?""",
        uid,
        i,
        i,
        uid,
        n + 1,
        offset(),
    ).fetchall()
    rows = []
    for mid, sender, body, created, seen in messages[:n]:
        if sender == i and not seen:
            sql("update messages set seen=1 where id=? and recipient=?", mid, uid)
            g.unread -= 1
        rows.append(
            (
                ("Я" if sender == uid else name) + " · " + created[5:16] + " — " + body,
                url("/user/" + str(sender)),
            )
        )
    return page(
        "Лично · " + name,
        more(rows, messages, n, {}) + [("К письмам", url("/mail"))],
        "" if g.safe else "HTTP открыт!",
        ("Отправить", [("msg", "Письмо")], request.path),
    )


@app.get("/books")
def library():
    q = request.args.get("q", "").strip()[:32]
    mode = request.args.get("by")
    letter = request.args.get("letter", "")[:3]
    author_id = request.args.get("author", type=int)
    g.db.create_function("fold", 1, str.casefold)
    g.db.create_function("book_sort", 1, books.sort_key)
    g.db.create_function("initial", 1, books.initial)
    n = 2 if g.v == "w" else 14
    if mode in ("author", "title") and not letter and not q:
        field = mode
        count = "count(distinct fold(author))" if mode == "author" else "count(*)"
        label = "Авторы" if mode == "author" else "Названия"
        letters = sql(f"""select initial({field}) letter,{count} from books
            group by letter order by book_sort(letter)""").fetchall()
        page_size = 6 if g.v == "w" else 80
        items = letters[offset() :]
        rows = [
            (f"{char} [{count}]", url("/books", by=mode, letter=char))
            for char, count in items[:page_size]
        ]
        return page(
            label,
            more(rows, items, page_size, {"by": mode}) + [("К книгам", url("/books"))],
            alphabet=True,
        )
    params = {}
    where = ""
    values = []
    heading = "Библиотека"
    if q:
        where = " where instr(fold(title||' '||author),?)"
        values = [q.casefold()]
        params = {"q": q}
        heading = "Поиск"
    elif author_id is not None:
        author = need("select author from books where id=?", author_id)[0]
        heading = author or "Без автора"
        where = " where fold(author)=?"
        values = [author.casefold()]
        params = {"author": author_id}
    elif mode in ("author", "title") and letter:
        where = f" where initial({mode})=?"
        values = [letter]
        params = {"by": mode, "letter": letter}
        heading = ("Авторы" if mode == "author" else "Названия") + " · " + letter
    if params.get("by") == "author":
        items = sql(
            """select min(id),author,count(*) from books where initial(author)=?
                     group by fold(author) order by book_sort(author) limit ? offset ?""",
            letter,
            n + 1,
            offset(),
        ).fetchall()
        rows = [
            (f"{author or 'Без автора'} [{count}]", url("/books", author=i))
            for i, author, count in items[:n]
        ]
        total = one(
            "select count(distinct fold(author)) from books where initial(author)=?",
            letter,
        )[0]
    else:
        total = one("select count(*) from books" + where, *values)[0]
        order = "book_sort(title),book_sort(author),id" if params else "id desc"
        items = sql(
            "select id,title,author from books"
            + where
            + " order by "
            + order
            + " limit ? offset ?",
            *values,
            n + 1,
            offset(),
        ).fetchall()
        rows = [
            (
                (
                    " · ".join(
                        filter(None, [title, author if author_id is None else ""])
                    )
                )[: 55 if g.v == "w" else 135],
                url("/books/" + str(i)),
            )
            for i, title, author in items[:n]
        ]
    more(rows, items, n, params)
    if params:
        if mode in ("author", "title"):
            rows.append(("К алфавиту", url("/books", by=mode)))
        rows.append(("Библиотека", url("/books")))
    else:
        authors = one(
            "select count(distinct fold(author)) from books where author!=''"
        )[0]
        rows[:0] = [
            (f"По авторам [{authors}]", url("/books", by="author")),
            (f"По названиям [{total}]", url("/books", by="title")),
        ]
    form = None
    if not params or (q and g.v != "w"):
        form = ("Найти", [("q", "Автор или название")], "/books")
    return page(
        f"{heading} [{total}]",
        rows,
        "" if items else "Не найдено" if params else "Пока нет книг",
        form,
        limit=32,
        shelf=not params,
    )


@app.get("/books/<int:i>")
def book_card(i):
    b = need("select * from books where id=?", i)
    n = one("select sum(length(body)) from pages where book=?", i)[0]
    rows = [("Читать онлайн", url("/book/" + str(i)))]
    note = (b["author"] or "Без автора") + f" · {n} знаков"
    if g.v != "w":
        rows += [
            ("Скачать книгу JAR", f"/books/{i}.jar"),
            ("Установить через JAD", f"/books/{i}.jad"),
        ]
        note += (
            ". Java ME · MIDP 2.0, CLDC 1.1. Без интернета. 5 — меню, 7/9 — страницы."
        )
    if b["author"]:
        rows.append(("Книги автора", url("/books", author=i)))
    rows += star_link("book", i)
    rows.append(("В библиотеку", url("/books")))
    return page(b["title"], rows, note, icons=[5, 1, 2, 11, 7, 5] if g.v == "x" else [])


@app.get("/books/<int:i>.<ext>")
def book_download(i, ext):
    if ext not in ("jar", "jad"):
        abort(404)
    b = need("select * from books where id=?", i)
    data = midlet.build(g.db, b)
    if ext == "jad":
        data = (
            midlet.manifest(b)
            + f"MIDlet-Jar-URL: {i}.jar\r\nMIDlet-Jar-Size: {len(data)}\r\n"
        ).encode()
    return Response(
        data,
        content_type=MIME[ext],
        headers={"Content-Disposition": f'inline; filename="{i}.{ext}"'},
    )


@app.get("/book/<int:i>")
def book(i):
    title, author = need("select title,author from books where id=?", i)
    length = one("select count(*) from pages where book=?", i)[0]
    step = {"w": 1, "x": 4, "h": 10}[g.v]
    pos = request.args.get("pos", 0, int)
    if pos < 0 or pos >= length:
        abort(404)
    body = "".join(
        row[0]
        for row in sql(
            "select body from pages where book=? and num>=? order by num limit ?",
            i,
            pos,
            step,
        )
    )
    rows = []
    if pos + step < length:
        rows.append(("Дальше", url(request.path, pos=pos + step)))
    if pos:
        rows.append(("Назад", url(request.path, pos=max(0, pos - step))))
    if g.user:
        mark = one(
            "select pos from favorites where owner=? and kind='book' and target=?",
            member(),
            i,
        )
        if mark and mark[0] != pos:
            rows.append(("К закладке", url(request.path, pos=mark[0])))
        rows.append(("Заложить", url(f"/mark/{i}/{pos}")))
        if mark:
            rows += star_link("book", i)
    rows.append(("О книге" if g.v == "w" else "О книге и JAR", url("/books/" + str(i))))
    rows.append(("Библиотека", url("/books")))
    caption = title + (" · " + author if not pos and author else "")
    return page(
        f"{caption[:28] if g.v == 'w' else caption} [{pos + 1}/{length}]",
        rows,
        body,
        reader=True,
    )


@app.route("/mark/<int:i>/<int:pos>", methods=["GET", "POST"])
def mark(i, pos):
    uid = member()
    need("select 1 from pages where book=? and num=?", i, pos)
    back = url("/book/" + str(i), pos=pos)
    if request.method == "POST":
        sql(
            """insert into favorites(owner,kind,target,pos) values(?,'book',?,?)
            on conflict(owner,kind,target) do update set pos=excluded.pos""",
            uid,
            i,
            pos,
        )
        return redirect(back, 303)
    return page(
        "Закладка",
        [("Назад", back)],
        f"Сохранить в избранном с позиции {pos + 1}?",
        ("Сохранить", [], request.path),
    )


@app.route("/admin", methods=["GET", "POST"])
def admin():
    if not g.safe or g.v != "h":
        abort(403)
    results = []
    if not g.admin:
        if request.method == "POST":
            key = os.getenv("ADMIN_PASSWORD")
            if not key or not hmac.compare_digest(
                key.encode(), value("pw", 160).encode()
            ):
                abort(403)
            session.clear()
            session["admin"] = True
            return jump("/admin")
        return page("Администрирование", form=("Войти", [("pw", "Пароль")], "/admin"))
    if request.method == "POST":
        op = value("op")
        i = request.form.get("id", type=int)
        if op == "upload":
            if i != 0:
                need("select id from categories where id=?", i)
            results = import_files(
                g.db, request.files.getlist("files"), i, request.form.get("profile", "")
            )
        elif op == "theme":
            skin = value("skin")
            if skin not in SKINS:
                abort(400)
            sql("insert or replace into settings values('skin',?)", skin)
        elif op == "books":
            results = books.publish(g.db, request.files.getlist("books"))
        elif op == "book":
            sql(
                "update books set title=?,author=? where id=?",
                value("title", 70),
                value("author", 60) if request.form.get("author", "").strip() else "",
                i,
            )
        elif op == "unbook":
            sql("delete from books where id=?", i)
            sql("delete from favorites where kind='book' and target=?", i)
        elif op == "toggle":
            kind = value("kind")
            if kind not in feeds.SOURCES:
                abort(400)
            if not sql("delete from hidden_feeds where kind=?", kind).rowcount:
                sql("insert into hidden_feeds values(?)", kind)
        elif op == "revise":
            sql(
                "update articles set tag=?,title=?,body=? where id=?",
                value("tag", 24),
                value("title", 62),
                value("body", 5000),
                i,
            )
        elif op in ["category", "rename"]:
            try:
                name = value("name", 32)
                if op == "category":
                    sql("insert into categories(name) values(?)", name)
                else:
                    sql("update categories set name=? where id=?", name, i)
            except sqlite3.IntegrityError:
                abort(400, "Категория уже есть")
        elif op == "drop":
            if i and i > 8:
                sql(
                    "delete from categories where id=? and not exists(select 1 from files where cat=?)",
                    i,
                    i,
                )
        elif op == "article":
            sql(
                "insert into articles(tag,title,body) values(?,?,?)",
                value("tag", 24),
                value("title", 62),
                value("body", 5000),
            )
        elif op == "site":
            href = value("href", 120)
            if not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?:/[^\s$]*)?", href):
                abort(400)
            try:
                sql(
                    "insert into links(section,label,href) values(?,?,?)",
                    value("section", 24),
                    value("label", 48),
                    href,
                )
            except sqlite3.IntegrityError:
                abort(400, "Ссылка уже есть")
        elif op == "unlink":
            sql("delete from links where id=?", i)
        elif op == "discard":
            sql("delete from articles where id=?", i)
            sql("delete from favorites where kind='article' and target=?", i)
        elif op == "block":
            sql("update users set blocked=1-blocked where id=?", i)
            sql("delete from tickets where user=?", i)
        elif op == "remove":
            sql("delete from posts where room='/topic/'||? or id=?", i, i)
        elif op == "unpublish":
            sql("delete from files where id=?", i)
            sql("delete from favorites where kind='file' and target=?", i)
        elif op == "edit":
            c = request.form.get("cat", type=int)
            need("select id from categories where id=?", c)
            sql(
                "update files set title=?,body=?,cat=? where id=?",
                value("title", 70),
                request.form.get("body", "")[:300],
                c,
                i,
            )
        else:
            abort(400)
        if op in ("book", "unbook"):
            return redirect(
                url(
                    "/admin",
                    bp=request.args.get("bp", 0, int),
                    bq=request.args.get("bq", "")[:50],
                )
                + "#books",
                303,
            )
        if op not in ("upload", "books"):
            return redirect(url("/admin", p=offset()), 303)
    bq = request.args.get("bq", "").strip()[:50]
    bp = max(0, request.args.get("bp", 0, int))
    g.db.create_function("fold", 1, str.casefold)
    return page(
        "Управление",
        admin_panel=True,
        stats={
            t: one("select count(*) from " + t)[0]
            for t in ("users", "posts", "articles", "links", "books")
        },
        books_list=sql(
            "select id,title,author from books where instr(fold(title||' '||author),?) order by id desc limit 21 offset ?",
            bq.casefold(),
            bp,
        ).fetchall(),
        bq=bq,
        bp=bp,
        channels=[
            (
                k,
                v[0],
                feeds.cached(k),
                one("select 1 from hidden_feeds where kind=?", k),
            )
            for k, v in feeds.SOURCES.items()
        ],
        articles=sql("select * from articles order by id desc"),
        directory=sql("select * from links order by section"),
        results=results,
        cats=categories(),
        members=sql("select id,name,blocked from users order by id desc"),
        posts=sql(
            "select posts.*,users.name from posts join users on author=users.id order by posts.id desc"
        ),
        library=sql("select * from files order by id desc limit 24 offset ?", offset()),
        start=offset(),
        count=one("select count(*) from files")[0],
    )


if __name__ == "__main__":
    app.run(port=5050)
