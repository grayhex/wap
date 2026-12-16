import hashlib
import hmac
import io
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
from itsdangerous import BadData, URLSafeTimedSerializer
from markupsafe import escape
from PIL import Image, ImageDraw, ImageOps
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import books
import branding
import catalog_admin
import chat
import cms
import directories
import feeds
import logos
import metrics
import midlet
import moby
import music
import nokia_composer
import phones
import sections
import studios
import theme_preview
import tones
import translations
import variants
from catalog import (
    ARTICLES,
    CATS,
    MIME,
    MODELS,
    ROOT,
    SEED,
    add,
    compatible_models,
    file_limit,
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
app.register_blueprint(catalog_admin.api)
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
    db.create_function("fold", 1, str.casefold)
    db.create_function("publisher", 1, variants.publisher)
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
  create table if not exists book_sources(
    book integer primary key references books on delete cascade,
    fb2 blob not null, annotation text not null, language text not null, year text not null
  );
  create table if not exists pages(book integer references books on delete cascade,num integer,body text,primary key(book,num)) without rowid;
  create table if not exists favorites(owner integer references users on delete cascade, kind text, target integer, pos integer default 0, unique(owner,kind,target));
  create table if not exists messages(id integer primary key,sender integer references users on delete cascade,recipient integer references users on delete cascade,body text,created default current_timestamp,seen integer default 0);
  create index if not exists inbox on messages(recipient,sender,id);
  create index if not exists outbox on messages(sender,recipient,id);
  create table if not exists game_info(file integer primary key references files on delete cascade,moby_id integer,facts text);
  create table if not exists settings(key text primary key,value text not null);
  create table if not exists hidden_feeds(kind text primary key);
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
            db.execute("pragma user_version=2")
        if db.execute("pragma user_version").fetchone()[0] < 3:
            db.execute("alter table users add column bio text default ''")
            db.execute("alter table users add column phone text default ''")
            db.execute("pragma user_version=3")
        if db.execute("pragma user_version").fetchone()[0] < 4:
            db.execute("alter table users add column memo text default ''")
            db.execute("pragma user_version=4")
        if db.execute("pragma user_version").fetchone()[0] < 6:
            refresh_seed_brand(db)
            db.execute("pragma user_version=6")
        if db.execute("pragma user_version").fetchone()[0] < 7:
            db.create_function("compatible", 3, compatible_models)
            db.execute("update files set models=compatible(cat,ext,size)")
            db.execute("pragma user_version=7")
        if db.execute("pragma user_version").fetchone()[0] < 8:
            cms.migrate(db)
        if db.execute("pragma user_version").fetchone()[0] < 9:
            db.create_function("compatible", 3, compatible_models)
            db.execute("update files set models=compatible(cat,ext,size)")
            db.execute("pragma user_version=9")
        if db.execute("pragma user_version").fetchone()[0] < 11:
            chat.migrate(db)
        if db.execute("pragma user_version").fetchone()[0] < 12:
            logos.populate(db)
            db.execute(
                "alter table books add column collection text not null default ''"
            )
            db.execute("pragma user_version=12")
        if db.execute("pragma user_version").fetchone()[0] < 13:
            db.execute(
                "create table subcategories(cat integer references categories(id) on delete cascade,name text,primary key(cat,name))"
            )
            db.execute(
                "update or ignore categories set name='Картинки' where id=5 and name='Обои'"
            )
            db.execute("update files set genre='Обои' where cat=5 and genre='Прочее'")
            db.execute("create index files_subcategory on files(cat,genre)")
            db.execute("delete from settings where key in ('logo_x','logo_xd')")
            db.execute("pragma user_version=13")
        if db.execute("pragma user_version").fetchone()[0] < 14:
            db.execute("drop table if exists rejar")
            db.execute("pragma user_version=14")
        if db.execute("pragma user_version").fetchone()[0] < 15:
            db.execute(
                "alter table files add column screen_source text not null default ''"
            )
            variants.backfill_screens(db)
            db.execute("pragma user_version=15")
        if db.execute("pragma user_version").fetchone()[0] < 16:
            db.execute(
                "alter table files add column original_name text not null default ''"
            )
            for _, name, _, _ in SEED:
                if name.endswith(".jar"):
                    db.execute(
                        "update files set original_name=? where hash=?",
                        (
                            name,
                            hashlib.sha256(Path("seed", name).read_bytes()).hexdigest(),
                        ),
                    )
            db.execute("pragma user_version=16")
        if db.execute("pragma user_version").fetchone()[0] < 17:
            music.migrate(db)
            db.execute("pragma user_version=17")
        if db.execute("pragma user_version").fetchone()[0] < 18:
            metrics.migrate(db)
            db.execute("alter table files add column added text")
            db.execute("alter table files add column last_download text")
            db.execute("""create trigger date_file after insert on files begin
                update files set added=current_timestamp where id=new.id; end""")
            db.execute("""create table file_votes(file integer references files on delete cascade,
                voter integer references users on delete cascade, score integer check(score in (-1,1)),primary key(file,voter))""")
            db.execute("""create trigger remove_comments after delete on files begin
                delete from posts where room='/comments/'||old.id; end""")
            db.execute("pragma user_version=18")
        if db.execute("pragma user_version").fetchone()[0] < 19:
            directories.migrate(db)
            db.execute("pragma user_version=19")
        if db.execute("pragma user_version").fetchone()[0] < 20:
            db.execute(
                "alter table files add column developer text not null default ''"
            )
            db.execute("pragma user_version=20")
        if db.execute("pragma user_version").fetchone()[0] < 21:
            db.execute(
                "create table section_icons(id integer primary key references categories(id) on delete cascade, data blob not null)"
            )
            db.execute(
                "create table folder_icons(id integer primary key references music_dirs(id) on delete cascade, data blob not null)"
            )
            db.execute("pragma user_version=21")
        if db.execute("pragma user_version").fetchone()[0] < 22:
            db.execute(
                "insert into articles(tag,title,body) values('nokia-composer',?,?)",
                (
                    "Как набрать мелодию в Nokia Composer",
                    (Path(__file__).parent / "seed/nokia-composer.txt").read_text(
                        encoding="utf-8"
                    ),
                ),
            )
            db.execute("pragma user_version=22")
        feeds.export(db)


init()


def sql(q, *args):
    return g.db.execute(q, args)


def one(q, *args):
    return sql(q, *args).fetchone()


def need(q, *args):
    return one(q, *args) or abort(404)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


FILTERS = (
    "c",
    "ext",
    "q",
    "size",
    "model",
    "letter",
    "sort",
    "genre",
    "p",
    "all",
    "dev",
    "tag",
    "folder",
)


def switch_version(mode):
    # Carry navigation state only. Never copy a PIN ticket to the HTML host.
    args = {
        k: v
        for k, v in request.args.items()
        if k not in ("v", "view", "s", "csrf", "grant", "pin", "pw")
    }
    path = request.path
    # Mode links issue GET requests. Leave CMS filters and form state behind.
    if (request.url_rule and "GET" not in request.url_rule.methods) or (
        mode != "h" and path in ("/admin", "/register")
    ):
        path = "/"
        args = {}
    for field in ("genre", "from_genre"):
        if args.get(field) and not args[field].isascii():
            args[field] = sections.slug(args[field])
    if mode:
        args["v"] = mode
    if mode == "x" and (
        g.view
        or phones.browser(
            request.user_agent.string.lower(), request.headers.get("Accept", "")
        )
    ):
        args["view"] = "1"
    if g.ticket and mode in ("x", "w"):
        args["s"] = g.ticket
    if mode == "h":
        args.pop("lite", None)
    return path + ("?" + urlencode(args) if args else "")


def default_order(section):
    row = one("select value from settings where key=?", "sort_" + str(section))
    return row[0] if row else "default"


def url(path="/", **kw):
    params = {"v": g.v}
    # Preserve catalogue context even without Referer, cookies or JavaScript.
    if g.v == "x" and path.startswith("/f/"):
        for field in FILTERS:
            key = field if request.path == "/files" else "from_" + field
            if request.args.get(key):
                item = request.args[key][:48]
                params["from_" + field] = (
                    sections.slug(item)
                    if field == "genre" and not item.isascii()
                    else item
                )
    if g.v == "x" and request.args.get("skin") in SKINS:
        params["skin"] = request.args["skin"]
    if g.v == "x" and request.args.get("font") in ("small", "medium", "large"):
        params["font"] = request.args["font"]
    if g.get("view"):
        params["view"] = "1"
    if g.v != "h" and request.args.get("lite") == "1":
        params["lite"] = 1
    if g.ticket:
        params["s"] = g.ticket
    return path + "?" + urlencode(params | kw)


def jump(path):
    return redirect(url(path), 303)


def value(key, maxlen=80):
    v = request.form.get(key, "").replace("\r\n", "\n").strip()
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
    if request.blueprint == catalog_admin.api.name:
        catalog_admin.authorize()
        request.max_content_length = (
            catalog_admin.VIDEO_UPLOAD_LIMIT
            if request.endpoint == "catalog_api.upload_video"
            else 5 * 1024**2
        )
        g.db = connect()
        return
    g.db = connect()
    ua = request.user_agent.string.lower()
    g.ot715 = bool(re.search(r"alcatel[ _/-]*(?:one[ _-]*touch|ot)?[ _/-]*715\b", ua))
    g.v = request.args.get("v")
    accept = request.headers.get("Accept", "")
    if g.v not in ("h", "x", "w"):
        if request.endpoint in ("admin", "login", "pin", "profile") or (
            request.method == "POST"
            and not request.args.get("s")
            and session.get("uid")
        ):
            g.v = "h"
        elif request.host.partition(":")[0].lower() == (
            os.getenv("WAP_DOMAIN") or "wap.gprs-club.ru"
        ):
            g.v = "x"
        elif (
            request.host.partition(":")[0].lower()
            == (os.getenv("DOMAIN") or "gprs-club.ru")
            and request.is_secure
        ):
            g.v = "h"
        else:
            g.v = phones.negotiate(ua, accept, g.ot715)
    g.view = g.v == "x" and (
        request.args.get("view") == "1"
        or phones.browser(ua, accept)
        and (
            "v" not in request.args
            or "text/html" in accept
            or "application/xhtml+xml" in accept
        )
    )
    g.safe = request.is_secure or not os.getenv("DOMAIN")
    if (
        not g.safe
        and g.v == "h"
        and request.endpoint
        in (
            "download",
            "preview",
            "picture",
            "picture_cms",
            "news_image",
            "brand_image",
            "counter",
            "operator_image",
            "avatar",
            "book_download",
        )
    ):
        g.v = "x"
    if not g.safe and g.v == "h":
        if request.method != "GET":
            abort(403)
        return redirect("https://" + os.environ["DOMAIN"] + request.full_path)
    g.ticket = ""
    uid = (
        session.get("uid")
        if g.safe and (g.v == "h" or (g.v == "x" and not request.args.get("s")))
        else None
    )
    if g.v != "h" and request.args.get("s"):
        t = one(
            "select user from tickets where hash=? and kind='session' and expiry>?",
            digest(request.args["s"]),
            time.time(),
        )
        if t:
            uid = t[0]
            g.ticket = request.args["s"]
    if (
        request.endpoint == "download"
        and request.args.get("grant")
        and request.view_args["ext"] == "jar"
    ):
        try:
            target, owner = URLSafeTimedSerializer(app.secret_key, salt="jar").loads(
                request.args["grant"], max_age=300
            )
            if target == request.view_args["i"]:
                uid = owner
        except BadData:
            pass
    g.user = one("select * from users where id=? and not blocked", uid)
    g.unread = (
        one(
            "select count(*) from messages join users on sender=users.id where recipient=? and not seen and not blocked",
            uid,
        )[0]
        if g.user
        else 0
    )
    chat.unread()
    g.admin = g.safe and g.v == "h" and session.get("admin") and not g.ticket
    if not g.admin and not g.user:
        cms.restrict(g.db)
    g.csrf = g.ticket or (
        session.setdefault("csrf", secrets.token_urlsafe(16))
        if g.v == "h" or g.user
        else ""
    )
    if one("select 1 from sms_codes where expiry<=?", time.time()):
        sql("delete from sms_codes where expiry<=?", time.time())
    if request.method == "POST":
        if request.endpoint == "admin" and "music" in request.args:
            if (
                not g.admin
                or not g.csrf
                or request.headers.get("X-CSRF-Token") != g.csrf
            ):
                abort(403)
            request.max_content_length = 16 * 1024**2
            return
        if request.path != "/admin" or not g.admin:
            request.max_content_length = (
                5 * 1024**2
                if request.endpoint == "profile" and g.user and g.v == "h"
                else 128 * 1024
            )
        sql("delete from attempts where at<?", time.time() - 60)
        if (
            one("select count(*) from attempts where ip=?", request.remote_addr)[0]
            >= 30
        ):
            abort(429)
        sql("insert into attempts values(?,?)", request.remote_addr, time.time())
        g.db.commit()
        anonymous_legacy = g.v != "h" and (
            request.endpoint == "logo_sms"
            or request.path == "/login"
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
        if request.blueprint != catalog_admin.api.name:
            metrics.record(r)
        g.db.commit()
    if r.status_code < 400 and g.get("removed"):
        # Recheck under the writer lock in case a concurrent import restored this hash.
        with g.db:
            sql("begin immediate")
            for digest_ in g.removed:
                if not one("select 1 from files where hash=?", digest_):
                    for suffix in ("", ".png"):
                        (ROOT / (digest_ + suffix)).unlink(missing_ok=True)
    r.vary.add("Accept")
    r.vary.add("User-Agent")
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
    if request.endpoint == "static" and r.status_code == 200:
        r.headers["Cache-Control"] = "public, max-age=86400"
    skin = request.args.get("skin")
    if (
        getattr(g, "v", "") in ("h", "x")
        and request.method == "GET"
        and r.status_code == 200
        and request.endpoint not in ("download", "book_download", "preview", "picture")
    ):
        if request.endpoint == "preferences" and request.args.get("font") in (
            "small",
            "medium",
            "large",
        ):
            r.set_cookie(
                "gprs_font",
                request.args["font"],
                max_age=31536000,
                httponly=True,
                secure=request.is_secure,
                samesite="Lax",
            )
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
    if request.endpoint == "admin":
        r.headers["Content-Security-Policy"] += (
            "; img-src 'self' blob:; media-src 'self' blob:"
        )
    if getattr(g, "v", "") == "x":
        r.headers["Content-Security-Policy"] += "; style-src 'unsafe-inline'"
    return r


@app.teardown_request
def close(err):
    if hasattr(g, "db"):
        g.db.close()


@app.errorhandler(HTTPException)
def error(e):
    if request.blueprint == catalog_admin.api.name:
        return {"error": e.description}, e.code
    if request.endpoint == "admin" and (
        "music" in request.args
        or "library" in request.args
        or "move_files" in request.args
        or request.accept_mimetypes.best == "application/json"
    ):
        return {
            "error": e.description
            if e.code == 400 and not e.description.isascii()
            else {
                403: "Сеанс истёк. Войдите в админку заново.",
                413: "Файл превышает лимит сервера.",
                429: "Слишком много запросов. Повторите через минуту.",
            }.get(e.code, "Проверьте данные и повторите запрос.")
        }, e.code
    if not hasattr(g, "ticket"):
        return "Ошибка", e.code
    return page(
        "Ошибка " + str(e.code),
        note=e.description
        if e.code in (400, 502) and not e.description[0:1].isascii()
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


def split_count(label):
    match = re.fullmatch(r"(.*) (\[\d+\])", label)
    return match.groups() if match else (label, "")


app.jinja_env.filters["xmltext"] = xml
app.jinja_env.filters["split_count"] = split_count
app.jinja_env.globals.update(
    u=url,
    kb=lambda size: kb(size),
    switch_version=switch_version,
    slug=sections.slug,
    topic_icon=sections.icon,
    asset=lambda path: asset(path),
    models=MODELS,
    fields={
        "realname": ("Имя", 32),
        "city": ("Город", 32),
        "status": ("Настроение", 48),
        "interests": ("Увлечения", 64),
        "bio": ("О себе", 80),
    },
    mimes=MIME,
    web="https://" + os.environ["DOMAIN"] if os.getenv("DOMAIN") else "",
)


def page(title, rows=(), note="", form=None, **data):
    data["online"] = cms.online(g.db)
    if request.endpoint in ("files", "folders", "search"):
        scope = one(
            "select id,name from categories where id=?", request.args.get("c", 0, int)
        )
        root = url("/files", c=scope["id"]) if scope else url("/files")
        up = data.get("back") or (root if scope else url())
        section_root = (
            request.endpoint == "files"
            and scope
            and set(request.args)
            <= {"c", "v", "view", "skin", "p", "s", "lite", "font"}
        )
        if section_root:
            up = url("/files")
        data["catalog_nav"] = [
            ("Вверх" if request.args.get("folder", 0, int) else "Назад", up)
        ]
        if root != up and request.endpoint != "search" and not section_root:
            data["catalog_nav"].append(("В раздел", root))
        data["catalog_nav"].append(("Главная", url()))
        if request.endpoint != "search":
            data["catalog_nav"].append(
                ("Поиск", url("/search", c=scope["id"]) if scope else url("/search"))
            )

    if g.v != "w" and request.endpoint in ("library", "book_card"):
        data["catalog_nav"] = [("Загрузки", url("/files"))]
        if request.endpoint == "book_card" or any(
            key in request.args for key in ("by", "q", "author", "folder")
        ):
            data["catalog_nav"].append(("Библиотека", url("/books")))

    data["custom_logo"] = bool(one("select 1 from settings where key='logo_h'"))
    if (
        request.endpoint == "detail"
        and (entry := data.get("software"))
        and entry["music_dir"]
    ):
        data["back"] = url("/files", c=entry["cat"], folder=entry["music_dir"])
    if g.v != "w":
        data.setdefault("back", back_link())
        if g.v == "x" and request.endpoint == "detail":
            filters = {
                k: request.args["from_" + k][:48]
                for k in FILTERS
                if request.args.get("from_" + k)
            }
            if filters:
                data["back"] = url("/files", **filters)
        default = one("select value from settings where key='skin'")
        g.default_skin = default[0] if default and default[0] in SKINS else "red"
        selected = request.args.get("skin", request.cookies.get("gprs_skin"))
        g.skin = selected if selected in SKINS else g.default_skin
        data["skins"] = SKINS
        data["font"] = request.args.get(
            "font", request.cookies.get("gprs_font", "small")
        )
        if data["font"] not in ("small", "medium", "large"):
            data["font"] = "small"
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

    if g.v == "w" and data.get("quick_games"):
        rows = data["quick_games"] + rows
    if g.v == "w" and len(note) > 260:
        p = max(0, request.args.get("part", 0, int))
        start = p * 260
        if start + 260 < len(note):
            rows = [("Дальше", url(request.path, part=p + 1)), *rows]
        note = note[start : start + 260]
    if g.v == "w" and request.path in ("/community", "/tools", "/files"):
        if request.path == "/community":
            data["icons"] = ["talk", "talk", "book", "users"]
        elif request.path == "/tools":
            data["icons"] = ["logo", "sms", "abc", "qr", "note", "phone", "sms"]
        elif not data.get("catalog"):
            data["icons"] = ["sections"] * len(rows)
    if g.v != "w":
        if request.path == "/tools":
            data["icons"] = [15, 16, 17, 18, 19, 12, 16]
        elif request.path == "/feeds":
            data["icons"] = [
                {"weather": 22, "news": 20, "stars": 23, "jokes": 24, "bash": 25}[kind]
                for kind, _, _ in streams()
            ]
        elif (
            g.v == "x"
            and request.path == "/files"
            and not data.get("catalog")
            and not data.get("game_cat")
            and not data.get("thumbs")
        ):
            data["icons"] = (
                [28]
                + ([21] if offset() == 0 and data.get("directory_menu") else [])
                + [
                    c["id"] if c["id"] <= 8 else 28
                    for c in categories()[max(0, offset() - 1) : offset() + 16]
                ]
            )
        elif request.path == "/community":
            data["icons"] = [9, 10, 25, 11]
        elif g.v == "x" and data.get("catalog"):
            data["fixed"] = {
                url("/f/" + str(f["id"]))
                for f in data["files"]
                if f["ext"] in ("jar", "sis", "sisx", "py")
            }
            data["thumbs"] = {
                url("/f/" + str(f["id"])): asset("/preview/" + str(f["id"]))
                if f["preview"]
                else "/static/app32.png"
                for f in data["files"]
                if f["preview"] or f["ext"] in ("jar", "sis", "sisx", "py")
            }
    data["graphics"] = request.args.get("lite") != "1"
    template = {
        "h": "page.html",
        "x": "mp.xml",
        "w": "nokia.wml" if data.get("nokia") else "wap.xml",
    }[g.v]
    return Response(
        render_template(template, title=title, rows=rows, note=note, form=form, **data),
        content_type={
            "h": "text/html",
            "w": "text/vnd.wap.wml",
            "x": "application/xhtml+xml" if g.view else "application/vnd.wap.xhtml+xml",
        }[g.v]
        + "; charset=utf-8",
    )


@app.get("/catalog-icon/<kind>/<int:key>.png")
def catalog_icon(kind, key):
    if kind == "sections":
        row = need(
            "select data from section_icons join categories using(id) where id=?", key
        )
    elif kind == "folders":
        row = need(
            "select data from folder_icons join music_dirs using(id) where id=? and section in (select id from categories)",
            key,
        )
    else:
        abort(404)
    return Response(row[0], mimetype="image/png")


def featured_categories():
    row = one("select value from settings where key='featured_categories'")
    return {int(v) for v in row[0].split(",") if v.isdecimal()} if row else {1, 4, 5}


def categories():
    return sql(
        """select categories.*,exists(select 1 from section_icons i where i.id=categories.id) has_icon,count(files.id) builds, count(case when ext='jar' then 1 end) jars,
        case when layout='games' then count(distinct case when ext='jar' then genre||char(0)||fold(title)||char(0)||publisher(info) end)
        else count(files.id) end n from categories left join files on cat=categories.id group by categories.id"""
    ).fetchall()


def count_books():
    return one("select count(*) from books")[0]


def catrows(cats):
    return [(f"{c['name']} [{c['n']}]", url("/files", c=c["id"])) for c in cats]


def room_count(room):
    return one(
        "select count(*) from posts join users on users.id=author where room=? and not blocked",
        room,
    )[0]


def community_menu():
    return [
        ("Форум", url("/forum"), room_count("/forum")),
        (
            "Чат",
            url("/chat"),
            one(
                "select count(*) from posts join users on author=users.id where not blocked and (room='/chat' or room like '/chat/%')"
            )[0],
        ),
        ("Гостевая", url("/guest"), room_count("/guest")),
        (
            "Люди",
            url("/people"),
            one("select count(*) from users where not blocked")[0],
        ),
    ]


def counted(menu):
    return [(f"{label} [{n}]", href) for label, href, n in menu]


def channels_config():
    if "rss" not in g:
        g.rss = feeds.settings(g.db)
    return g.rss


def feed_data(kind):
    return feeds.cached(kind, channels_config().get(kind))


def streams():
    hidden = {r[0] for r in sql("select kind from hidden_feeds")}
    return [
        (
            kind,
            channels_config().get(kind, {}).get("name", source[0]),
            len(feed_data(kind)["items"]),
        )
        for kind, source in feeds.SOURCES.items()
        if kind not in hidden
    ]


@app.get("/online")
def visitors():
    active = sql(
        "select users.name,users.id,version from visits left join users on users.id=uid and not blocked where seen>? order by seen desc",
        time.time() - 300,
    ).fetchall()
    summary = " · ".join(
        label + " " + str(sum(r[2] == v for r in active))
        for v, label in [("w", "WML"), ("x", "WAP 2"), ("h", "HTML")]
    )
    rows = [
        (
            name + " · " + {"w": "WML", "x": "WAP 2", "h": "HTML"}[v],
            url("/user/" + str(i)),
        )
        for name, i, v in active
        if name
    ]
    n = 5 if g.v == "w" else 24
    return page(
        "За 5 минут",
        more(rows[offset() : offset() + n], rows[offset() :], n, {}),
        summary + "\nВ скобках участники / гости",
        back=url(),
    )


@app.get("/sections")
def sections_index():
    rows = [
        (m["name"], url("/section/" + str(m["id"])))
        for m in sql("select id,name from menu order by id limit 6 offset ?", offset())
    ]
    return page("Разделы", more(rows[:5], rows, 5, {}))


@app.get("/section/<int:i>")
def section(i):
    title = need("select name from menu where id=?", i)[0]
    n = 4 if g.v == "w" else 15
    items = sql(
        "select id,title from articles where section=? order by id desc limit ? offset ?",
        i,
        n + 1,
        offset(),
    ).fetchall()
    return page(
        title,
        more([(t, url("/read/" + str(j))) for j, t in items[:n]], items, n, {}),
        "" if items else "Пока нет записей",
    )


@app.get("/image/<int:i>")
def picture_cms(i):
    row = need(
        "select data from pictures where id=? and (file in (select id from files) or article in (select id from articles))",
        i,
    )
    return Response(row[0], content_type="image/jpeg")


def illustration(i):
    pic = one("select id from pictures where article=?", i)
    return asset("/image/" + str(pic[0])) if pic else None


def asset(path):
    return (
        path + ("?" if "?" not in path else "&") + "s=" + g.ticket + "&v=" + g.v
        if g.ticket
        else path
    )


def front(channels):
    visible = {k for k, _, _ in channels}
    city = one("select value from settings where key='city'")
    city = city[0] if city else "Москва"
    weather = ""
    if "weather" in visible:
        doc = feeds.cached("weather")
        for name, body, _ in doc["items"]:
            if name == city:
                weather = (
                    name
                    + " "
                    + body.split(" · ")[-1].split(", ветер")[0]
                    + (" · архив" if doc["failed"] else "")
                )
    news = feed_data("news")["items"] if "news" in visible else []
    pinned = one(
        "select id,title,body from articles where pinned order by id desc limit 1"
    )
    return {
        "weather": weather,
        "headline": news[0][0] if news else "",
        "pinned": pinned,
        "cover": illustration(pinned[0]) if pinned else None,
        "sections": sql(
            "select menu.*,count(articles.id) n from menu left join articles on section=menu.id group by menu.id"
        ).fetchall(),
    }


def back_link():
    # Local parent remains usable when a WAP proxy strips Referer.
    path = request.path
    if path.startswith("/chat/") and path != "/chat/rooms":
        parts = path.split("/")
        return url("/chat/" + parts[2]) if len(parts) > 3 else url("/chat/rooms")
    if path.startswith("/section/"):
        return url("/sections")
    if path.startswith("/feeds/"):
        return url(path.rsplit("/", 1)[0])
    if path.startswith("/read/"):
        return url("/journal")
    if path.startswith("/book/"):
        return url("/books/" + path.rsplit("/", 1)[1])
    if path == "/books" and request.args.get("folder"):
        return url("/books", by="folders")
    if path.startswith("/book"):
        return (
            url("/books")
            if path != "/books" or any(k in request.args for k in ("author", "by", "q"))
            else url("/files")
        )
    if path == "/folders" and request.args.get("ext"):
        return url("/folders", c=request.args.get("c"))
    if path == "/files" and request.args.get("genre") and request.args.get("c"):
        return url("/files", c=request.args["c"])
    if path == "/files" and request.args.get("letter"):
        return url("/folders", c=request.args.get("c"), ext=request.args.get("ext"))
    if path == "/search" and request.args.get("by"):
        return url("/search")
    if path.startswith(("/mail", "/favorites", "/profile")):
        return url("/account")
    if path.startswith("/tools/"):
        return url("/tools")
    if path.startswith("/topic/"):
        return url("/forum")
    if path in ("/folders", "/files") and request.args.get("c"):
        return url("/files")
    return url()


GAME_SCREENS = "group_concat(distinct case when screen_source!='' then '≈'||size else nullif(size,'') end)"


def game_tags(info, genre, raw, developer=""):
    facts = json.loads(raw) if raw else {}
    vendor = ((info or "").split(" · ") + [""])[1]
    names = (
        [developer]
        if developer
        else facts.get("developers") or [facts.get("developer") or vendor]
    )
    genres = [genre, *facts.get("genres", [])]
    return {
        "dev": {
            digest(name.strip().casefold())[:16]: name for name in names if name.strip()
        },
        "tag": {sections.slug(name): name for name in genres if name},
    }


def games(cat):
    c = cat["id"]
    genre = sections.resolve(g.db, c, request.args.get("genre", "")[:40])
    q = request.args.get("q", "").strip()[:48]
    sort = request.args.get("sort")
    g.db.create_function("fold", 1, str.casefold)
    n = 4 if g.v == "w" else 18
    facet = "dev" if request.args.get("dev") else "tag"
    key = request.args.get(facet, "")[:48]
    if not key and not genre and not q and sort not in ("new", "top", "all"):
        items = sql(
            "select genre,count(distinct fold(title)||char(0)||publisher(info)) from files where cat=? and ext='jar' group by genre order by fold(genre) limit ? offset ?",
            c,
            n + 1,
            offset(),
        ).fetchall()
        rows = [
            (f"{name} [{count}]", url("/files", c=c, genre=sections.slug(name)))
            for name, count in items[:n]
        ]
        return page(
            cat["name"],
            more(rows, items, n, {"c": c}),
            game_cat=c,
            topics={
                url("/files", c=c, genre=sections.slug(name)): sections.icon(
                    name, "arcade"
                )
                for name, _ in items[:n]
            },
            game_total=next(r for r in categories() if r["id"] == c),
            limit=48,
            quick_games=[
                ("Новинки", url("/files", c=c, sort="new")),
                ("Популярные", url("/files", c=c, sort="top")),
                ("Все", url("/files", c=c, sort="all")),
            ],
            back=url("/files"),
        )
    order = {"top": "sum(downloads) desc", "new": "max(id) desc"}.get(
        sort if sort in ("new", "top") else default_order(c), "fold(title)"
    )
    params = {"c": c, "genre": sections.slug(genre), "q": q, "sort": sort or "all"}
    having = ""
    if key:
        params[facet] = key
        g.db.create_function(
            "has_tag",
            4,
            lambda info, genre, raw, developer: (
                key in game_tags(info, genre, raw, developer)[facet]
            ),
        )
        having = "having has_tag(max(info),genre,max(facts),max(developer))"
    items = sql(
        f"""select min(id),title,count(*),max(case when preview then id end),genre,sum(downloads),{GAME_SCREENS},max(info),max(facts),max(developer)
        from files left join game_info on game_info.file=files.id
        where ext='jar' and cat=? and (?='' or genre=?) and (?='' or matches(title||' '||original_name||' '||variant))
        group by genre,fold(title),publisher(info) {having}
        order by {order},min(id) limit ? offset ?""",
        c,
        genre,
        genre,
        q.casefold(),
        n + 1,
        offset(),
    ).fetchall()
    rows = [(f"{t} [{count}]", url("/f/" + str(i))) for i, t, count, *_ in items[:n]]
    tags = {
        url("/f/" + str(r[0])): game_tags(r[7], r[4], r[8], r[9]) for r in items[:n]
    }
    heading = (
        next(iter(tags.values()))[facet][key] if key and tags else genre or cat["name"]
    )
    return page(
        heading,
        more(rows, items, n, params),
        "" if items else "Не найдено",
        game_tags=tags,
        game_section=c,
        game_rows={url("/f/" + str(r[0])): r for r in items[:n]},
        fixed=True,
        thumbs={
            url("/f/" + str(i)): asset("/preview/" + str(pic))
            if pic
            else "/static/game32.png"
            for i, _, _, pic, *_ in items[:n]
        },
        back=url("/files", c=c),
    )


def kb(n):
    return f"{n / 1024:.1f} КБ".replace(".", ",")


def game_credit(versions):
    return next(
        (
            d
            for v in versions
            if (d := one("select * from game_info where file=?", v["id"]))
        ),
        None,
    )


def software(f, versions, body, back, photos=(), shot=0, *, game=False, kind="app"):
    credit = game_credit(versions)
    builds = []
    for v in versions[offset() : offset() + 12]:
        key = str(v["id"])
        jar = v["ext"] == "jar"
        parts = (v["info"] or "").split(" · ")
        builds.append(
            {
                "link": asset("/d/" + key + "." + v["ext"]),
                "format": v["ext"].upper(),
                "jad": asset("/d/" + key + ".jad") if jar else None,
                "size": kb(v["bytes"]),
                "screen": v["size"],
                "estimated": bool(v["screen_source"]),
                "variant": v["variant"]
                if kind != "theme" and (len(versions) > 1 or not jar)
                else "",
                "tags": parts[2:] if jar else [],
                "platform": v["info"] if not jar else "",
                "models": v["models"].split(";")
                if kind == "app" and not jar and v["size"] and v["models"]
                else [],
                "downloads": v["downloads"],
            }
        )
    expanded = request.args.get("full") == "1"
    description_link = ""
    body = body or ""
    if len(body) > 240:
        options = {"shot": shot, "p": offset()}
        if not expanded:
            options["full"] = 1
            end = body.rfind(" ", 160, 241)
            body = body[: end if end > 0 else 240].rstrip() + "…"
        description_link = url(request.path, **options)
    badges = game_tags(
        f["info"] if f["ext"] == "jar" else "",
        f["genre"],
        credit["facts"] if credit else None,
        f["developer"],
    )
    folder = (
        directories.directory(g.db, f["music_dir"], f["cat"])
        if f["music_dir"]
        else None
    )
    theme = None
    if kind == "theme":
        embedded = theme_preview.load(ROOT / f["hash"], f["ext"])
        models = ""
        if folder:
            match = re.search(r"\d{2,4}[xх×]\d{2,4}\s*\(([^()]+)\)", folder["path"])
            models = match[1] if match else ""
        theme = {
            "author": f["developer"] or embedded.author,
            "version": f["variant"],
            "format_version": embedded.version,
            "cover": asset("/theme-preview/" + str(f["id"]))
            if embedded.image
            else None,
            "models": models,
        }
    return page(
        f["title"],
        more([], versions[offset() :], 12, {}) + star_link("file", f["id"]),
        software=f,
        facts=json.loads(credit["facts"]) if credit else {},
        moby_id=credit["moby_id"] if credit else None,
        downloaded=sum(v["downloads"] for v in versions),
        builds=builds,
        version_count=len(versions),
        badges=badges,
        is_game=game,
        card_kind=kind,
        theme=theme,
        software_folder=folder,
        software_icon=directories.icon(folder["name"], f["cat"])
        if folder
        else "folder",
        description=body,
        description_link=description_link,
        expanded=expanded,
        photos=photos,
        shot=shot,
        back=back,
    )


def game_detail(f):
    g.db.create_function("fold", 1, str.casefold)
    versions = sql(
        "select * from files where cat=? and genre=? and fold(title)=? and publisher(info)=? and ext='jar' order by size,id",
        f["cat"],
        f["genre"],
        f["title"].casefold(),
        variants.publisher(f["info"]),
    ).fetchall()
    images = [
        asset("/image/" + str(r[0]))
        for r in sql(
            "select pictures.id from pictures join files on file=files.id where cat=? and genre=? and fold(title)=? and publisher(info)=? order by pictures.id limit 16",
            f["cat"],
            f["genre"],
            f["title"].casefold(),
            variants.publisher(f["info"]),
        )
    ]
    pos = request.args.get("shot", 0, int) % max(1, len(images))
    if g.v != "w":
        return software(
            f,
            versions,
            next((v["body"] for v in versions if v["body"]), ""),
            url("/files", c=f["cat"], genre=sections.slug(f["genre"])),
            images,
            pos,
            game=True,
        )
    rows = []
    for v in versions:
        key = str(v["id"])
        label = (
            (("~" if v["screen_source"] else "") + (v["size"] or "Экран ?"))
            + " · "
            + (v["variant"] or "№" + key)
            + f" · {v['bytes'] // 1024} КБ · ↓{v['downloads']}"
        )
        rows.extend(
            [
                (label + " JAR", asset("/d/" + key + ".jar")),
                ("JAD", asset("/d/" + key + ".jad")),
            ]
        )
    n = 2 if g.v == "w" else 30
    nav = more(rows[offset() : offset() + n], rows[offset() :], n, {}) + star_link(
        "file", f["id"]
    )
    # Keep the WML deck short. Link the primary genre and first developer.
    credit = game_credit(versions)
    badges = game_tags(f["info"], f["genre"], credit["facts"] if credit else None)
    for facet in ("tag", "dev"):
        if badges[facet]:
            key, name = next(iter(badges[facet].items()))
            nav.append((name[:26], url("/files", c=f["cat"], **{facet: key})))
    text = next((v["body"] for v in versions if v["body"]), "")
    return page(
        f["title"],
        nav,
        text + "\n" + f["genre"] + " · " + f["info"],
        file=None if images else f,
        photos=images,
        shot=pos,
        back=url("/files", c=f["cat"], genre=sections.slug(f["genre"])),
    )


@app.get("/")
def home():
    cats = categories()
    total = sum(c["n"] for c in cats)
    counts = {"articles": one("select count(*) from articles")[0]}
    book_count = count_books()
    channels = streams()
    panel = front(channels)
    community = community_menu()
    links = [
        (f"Загрузки [{total + book_count}]", url("/files")),
        ("Новинки", url("/files", sort="new")),
        ("Поиск", url("/search")),
        (f"Сервисы [{len(TOOLS)}]", url("/tools")),
        (f"Журнал [{counts['articles']}]", url("/journal")),
        (f"Ленты [{sum(c[2] for c in channels)}]", url("/feeds")),
    ]
    if g.v == "w":
        posts = sum(n for _, _, n in community[:3])
        links.append((f"Общение [{posts}]", url("/community")))
    else:
        links.extend(counted(community))
    if g.v == "w" and panel["sections"]:
        links.append(("Разделы", url("/sections")))
    if g.ticket and g.v == "w":
        if request.args.get("rest"):
            return page("Меню", links[2:6] + links[7:], rest=True)
        links = links[:2] + [links[6], ("Ещё разделы", url(rest=1))]
    return page(
        "GPRS club",
        links,
        home=True,
        featured_categories=featured_categories(),
        icons=["get", "new", "talk", "sections"]
        if g.ticket and g.v == "w"
        else [
            "get",
            "new",
            "find",
            "tools",
            "news",
            "feed",
            "talk",
            "sections",
        ]
        if g.v == "w"
        else [],
        logo_count=one("select count(*) from operators")[0],
        counts=counts,
        book_count=book_count,
        channels=channels,
        total=total + book_count,
        tools_count=len(TOOLS),
        java=next((c for c in cats if c["id"] == 1), None),
        community=community,
        phone_count=len(phones.NOTES),
        **panel,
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


def operator_bitmap(i):
    return bytes([0, 0, 72, 14]) + need("select bitmap from operators where id=?", i)[0]


@app.get("/operator/<int:i>.<ext>")
def operator_image(i, ext):
    raw = operator_bitmap(i)
    if ext == "wbmp":
        return Response(raw, mimetype=MIME["wbmp"])
    if ext == "png":
        return Response(
            encode(Image.frombytes("1", (72, 14), raw[4:]), "png"), mimetype="image/png"
        )
    if ext == "otb":
        return Response(ota(raw), mimetype="image/vnd.nokia.ota-bitmap")
    abort(404)


def logo_gallery():
    i = request.args.get("id", type=int)
    topic = request.args.get("topic", 0, int)
    args = {"topic": topic} if topic else {}
    if i:
        title = need("select title from operators where id=?", i)[0]
        base = "/operator/" + str(i)
        rows = [("WBMP", base + ".wbmp"), ("Nokia OTA", base + ".otb")]
        if logos.gateway(g.db)["enabled"]:
            rows.append(("Получить по SMS", url("/logo-sms/" + str(i))))
        if g.admin:
            rows.append(("В редактор", url("/admin", logo=i) + "#operators"))
        return page(
            f"№{i} · {title}",
            rows + [("К логотипам", url("/tools/logo", p=offset(), **args))],
            generated=base + (".wbmp" if g.v == "w" else ".png")
            if request.args.get("lite") != "1"
            else None,
            back=url("/tools/logo", p=offset(), **args),
        )
    n = {"w": 3, "x": 10, "h": 20}[g.v]
    if request.args.get("topics"):
        groups = sql(
            "select min(id),title,count(*) from operators group by title order by min(id) limit ? offset ?",
            n + 1,
            offset(),
        ).fetchall()
        return page(
            "По темам",
            more(
                [
                    (f"{t[:20]} [{count}]", url("/tools/logo", topic=num))
                    for num, t, count in groups[:n]
                ],
                groups,
                n,
                {"topics": 1},
            ),
            back=url("/tools/logo"),
        )
    title = (
        need("select title from operators where id=?", topic)[0]
        if topic
        else "Логотипы оператора"
    )
    items = sql(
        "select id,title from operators where ?=0 or title=? order by id desc limit ? offset ?",
        topic,
        title,
        n + 1,
        offset(),
    ).fetchall()
    total = one("select count(*) from operators where ?=0 or title=?", topic, title)[0]
    return page(
        f"{title} [{total}]",
        more([], items, n, args)
        + [("По темам", url("/tools/logo", topics=1))]
        + ([("Все", url("/tools/logo"))] if topic else []),
        operators=items[:n],
        logo_args=args,
        position=offset(),
        back=url("/tools"),
    )


@app.route("/logo-sms/<int:i>", methods=["GET", "POST"])
def logo_sms(i):
    cfg = logos.gateway(g.db)
    if not cfg["enabled"]:
        abort(404)
    raw = operator_bitmap(i)
    if request.method == "POST":
        key = digest(value("code", 12))
        row = one(
            "delete from sms_codes where hash=? and expiry>? returning phone,network",
            key,
            time.time(),
        )
        if not row:
            abort(400, "Код истёк или неверен")
        g.db.commit()  # Never replay a billable request, including after a timeout.
        logos.send(cfg, *row, raw)
        return page("SMS", note="Шлюз принял сообщение.")
    return page(
        f"Логотип №{i}",
        note="Одноразовый код выдаёт администратор для вашего номера.",
        form=("Отправить", [("code", "Код")], request.path),
        limit=12,
    )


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
    if slug == "logo" and request.method == "GET":
        return logo_gallery()
    title = TOOLS[slug]
    back = [("Все сервисы", url("/tools"))]
    if slug == "share":
        address = "https://" + (os.getenv("DOMAIN") or "gprs-club.ru") + "/"
        wap = "http://" + (os.getenv("WAP_DOMAIN") or "wap." + address[8:-1]) + "/"
        code = (
            "/render/qr."
            + ("wbmp" if g.v == "w" else "png")
            + "?"
            + urlencode({"text": address, "v": g.v})
        )
        return page(
            title,
            [(address, address), (wap, wap)] + back,
            "Передайте адрес другу. Для старого телефона используйте HTTP.",
            generated=code
            if request.args.get("lite") != "1" and len(address.encode()) <= 64
            else None,
        )
    if slug == "phones":
        model = request.args.get("phone")
        if model:
            if model not in phones.NOTES:
                abort(404)
            year, standard, body = phones.NOTES[model]
            rows = (
                [("Подобрать файлы", url("/files", model=model))]
                if model in MODELS
                else []
            )
            if model == "Nokia 3310":
                rows = [("Логотипы оператора", url("/tools/logo"))]
            parent = url("/tools/phones", p=offset())
            return page(
                model,
                rows + [("Все телефоны", parent)],
                f"{year} · {standard}\n{body}",
                back=parent,
            )
        models = list(phones.NOTES.items())[offset() :]
        limit = 5 if g.v == "w" else len(phones.NOTES)
        rows = [
            (name + " · " + data[0], url("/tools/phones", phone=name, p=offset()))
            for name, data in models[:limit]
        ]
        return page(
            f"Телефоны [{len(phones.NOTES)}]",
            more(rows, models, limit, {}) + back,
            icons=[12] * len(rows) if g.v != "w" else None,
        )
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
    c = request.args.get("c", 0, int)
    scope = {"c": c} if c else {}
    if key in ("ext", "size"):
        column = {"ext": "ext", "size": "size"}[key]
        items = sql(
            f"select distinct {column} from files where {column}!='' and (?=0 or cat=?) order by {column}",
            c,
            c,
        ).fetchall()
        choices = [item[0] for item in items]
        if key == "ext" and "jar" in choices:
            choices.append("jad")
        n = 6 if g.v == "w" else 16
        rows = [
            (v.upper() if key == "ext" else v, url("/files", **scope, **{key: v}))
            for v in choices[offset() : offset() + n]
        ]
        return page(
            "Формат" if key == "ext" else "Экран",
            more(rows, choices[offset() :], n, {"by": key, **scope}),
            back=url("/search", **scope),
            picker=True,
        )
    return page(
        "Поиск · "
        + need("select name from categories where id=?", request.args["c"])[0]
        if request.args.get("c")
        else "Поиск",
        [
            ("По телефону", url("/tools/phones")),
            ("По формату", url("/search", by="ext", **scope)),
            ("По экрану", url("/search", by="size", **scope)),
        ],
        form=("Найти", [("q", "Файл")], "/files"),
        search_cat=request.args.get("c", 0, int),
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
    links.append(("Все файлы раздела", url("/files", c=c, all=1)))
    return page(
        title, links, alphabet=bool(ext), topics={href: "folder" for _, href in links}
    )


def tree_page(section, title):
    books_mode = section == 0

    def location(node):
        return (
            url("/books", by="folders", node=node)
            if books_mode
            else url("/files", c=section, folder=node)
        )

    folder = request.args.get("node" if books_mode else "folder", 0, int)
    node = (
        need("select * from music_dirs where id=? and section=?", folder, section)
        if folder
        else None
    )
    loose = section in (2, 3) and not folder and request.args.get("loose") == "1"
    dirs = [] if loose else directories.children(g.db, folder, section)
    if books_mode:
        source = " from books where music_dir is ?"
        args = (folder or None,)
        columns = "id,title,author"
        ordering = "book_sort(author),book_sort(title)"
    else:
        source = " from files where cat=? and music_dir is ?"
        args = (section, folder or None)
        columns = "id,title,bytes,ext,preview,size,screen_source,cat"
        ordering = {"top": "downloads desc", "new": "id desc"}.get(
            default_order(section), "fold(title)"
        )
    direct = one("select count(*)" + source, *args)[0]
    if node and not dirs and not direct:
        abort(404)
    if node:
        title = node["name"]
    if loose:
        title = "Без папки"
    total = direct + sum(d["n"] for d in dirs)
    n = 4 if g.v == "w" else 15
    start = offset()
    links = [
        (f"{d['name'][:42] if g.v == 'w' else d['name']} [{d['n']}]", location(d["id"]))
        for d in dirs[start : start + n]
    ]
    # Legacy uploads at the root have a single entry alongside the folders.
    unfiled = bool(direct and not node and not loose and section in (2, 3))
    count_here = len(dirs) + (1 if unfiled else direct)
    if unfiled and start <= len(dirs) < start + n:
        links.append((f"Без папки [{direct}]", url("/files", c=section, loose=1)))
    tracks = {}
    if not unfiled and len(links) < n:
        for f in sql(
            "select "
            + columns
            + source
            + " order by "
            + ordering
            + ",id limit ? offset ?",
            *args,
            n - len(links),
            max(0, start - len(dirs)),
        ):
            href = url(("/books/" if books_mode else "/f/") + str(f["id"]))
            label = f["title"]
            if books_mode:
                if f["author"]:
                    label += " · " + f["author"]
            else:
                tracks[href] = f
            links.append((label[:36] if g.v == "w" else label, href))
    params = (
        {"by": "folders", "node": folder}
        if books_mode
        else {"c": section, "folder": folder}
    )
    if loose:
        params["loose"] = 1
    more(links, range(max(0, count_here - start)), n, params)
    back = (
        url("/files", c=section)
        if loose
        else location(max(0, node["parent"]))
        if node
        else url("/books" if books_mode else "/files")
    )
    if not node and section == 4:
        links.append(("Все мелодии", url("/files", c=4, all=1)))
    if books_mode and g.v == "w":
        links.append(("Вверх", back))
    return page(
        f"{title[:32] if g.v == 'w' else title} [{total}]",
        links,
        tracks=tracks,
        custom_icons={
            location(d["id"]): asset(f"/catalog-icon/folders/{d['id']}.png")
            for d in dirs[start : start + n]
            if d["has_icon"]
        },
        topics={
            location(d["id"]): directories.icon(d["name"], section)
            for d in dirs[start : start + n]
        },
        music_back=back if books_mode else None,
        back=back,
    )


@app.get("/files")
def files():
    g.db.create_function("fold", 1, str.casefold)
    terms = (
        request.args.get("q", "").strip()[:48].casefold().replace("ё", "е").split()[:12]
    )

    def matches(text):
        text = (text or "").casefold().replace("ё", "е")
        return all(term in text for term in terms)

    g.db.create_function("matches", 1, matches)
    args = {
        k: request.args[k].strip()[:48]
        for k in ("q", "c", "model", "size", "ext", "letter", "sort")
        if request.args.get(k, "").strip()
    }
    cats = categories()
    if args.get("c") == "books":
        return redirect(
            url(
                "/books",
                **{
                    k: request.args[k]
                    for k in ("by", "q", "author", "letter", "folder", "node", "p")
                    if k in request.args
                },
            ),
            302,
        )
    if (
        not args
        and "all" not in request.args
        and ("p" not in request.args or "menu" in request.args)
    ):
        n = {"w": 5, "x": 16, "h": 24}[g.v]
        start = offset()
        highlights = featured_categories()
        entries = [
            (f"Библиотека [{count_books()}]", url("/books")),
            *catrows(cats),
        ]
        shown = entries[start : start + n]
        return page(
            "Загрузки",
            more(
                [
                    (
                        f"Все файлы [{sum(c['builds'] for c in cats)}]",
                        url("/files", all=1),
                    ),
                    *shown,
                ],
                entries[start:],
                n,
                {"menu": 1},
            ),
            menu_highlights={
                url("/files", c=c["id"]) for c in cats if c["id"] in highlights
            },
            directory_menu=True,
            topics={
                **{url("/files", c=c["id"]): "folder" for c in cats},
                url("/books"): "folder",
            }
            if g.v == "h"
            else None,
            custom_icons={
                url("/books"): "/static/reader.png",
                **{
                    url("/files", c=c["id"]): asset(
                        f"/catalog-icon/sections/{c['id']}.png"
                    )
                    for c in cats
                    if c["has_icon"]
                },
            },
        )
    if "c" in args:
        cat = need("select * from categories where id=?", args["c"])
        developer = request.args.get("dev", "").strip()[:16]
        if developer and cat["layout"] != "games":
            args["dev"] = developer
            g.db.create_function(
                "developer_key",
                2,
                lambda name, info: digest(
                    (name or ((info or "").split(" · ") + [""])[1]).strip().casefold()
                )[:16],
            )
        if set(args) == {"c"} and "browse" in request.args:
            return redirect(url("/files", c=cat["id"]), 302)
        if (
            set(args) == {"c"}
            and not any(request.args.get(k) for k in ("dev", "tag"))
            and (
                "folder" in request.args
                or cat["layout"] == "music"
                or (
                    cat["id"] != 4
                    and one(
                        "select 1 from files where cat=? and music_dir is not null limit 1",
                        cat["id"],
                    )
                )
            )
            and "all" not in request.args
            and not request.args.get("genre")
        ):
            return tree_page(cat["id"], cat["name"])
        if cat["layout"] == "games" and not set(args).intersection(
            ("ext", "letter", "size", "model")
        ):
            return games(cat)
        if (
            (
                cat["id"] in (2, 5, 8)
                or cat["layout"] == "genres"
                or one("select 1 from subcategories where cat=?", cat["id"])
            )
            and set(args) == {"c"}
            and "all" not in request.args
            and not request.args.get("genre")
        ):
            n = 5 if g.v == "w" else 18
            groups = sql(
                "select genre,count(*) from files where cat=? group by genre order by fold(genre) limit ? offset ?",
                cat["id"],
                n + 1,
                offset(),
            ).fetchall()
            rows = [
                (
                    f"{name} [{count}]",
                    url("/files", c=cat["id"], genre=sections.slug(name)),
                )
                for name, count in groups[:n]
            ]
            rows.append(("Все файлы", url("/files", c=cat["id"], all=1)))
            return page(
                cat["name"],
                more(rows, groups, n, {"c": cat["id"]}),
                back=url("/files"),
                topics={
                    url(
                        "/files", c=cat["id"], genre=sections.slug(name)
                    ): sections.icon(
                        name,
                        {5: "wallpapers", 8: "films", 4: "clips"}.get(
                            cat["id"], "other"
                        ),
                    )
                    for name, _ in groups[:n]
                },
            )
        if request.args.get("genre"):
            args["genre"] = request.args["genre"][:40]
        if (
            cat["layout"] == "alpha"
            and set(args) == {"c"}
            and "all" not in request.args
        ):
            return redirect(url("/folders", c=cat["id"]), 302)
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
        if k == "genre":
            cond.append("genre=?")
            vals.append(sections.resolve(g.db, args["c"], v))
            args[k] = sections.slug(vals[-1])
        elif k == "dev":
            cond.append("developer_key(developer, info)=?")
            vals.append(v)
        elif k == "letter":
            cond.append("initial(title)=?")
            vals.append(v.upper())
        elif k == "q":
            cond.append(
                "matches(title||' '||original_name||' '||variant||' '||coalesce(info,'')||' '||coalesce(body,''))"
            )
        elif k == "model":
            cond.append("instr(fold(models),?)")
            vals.append(v.casefold())
        else:
            cond.append(("cat" if k == "c" else k) + "=?")
            vals.append(v.lower().replace("х", "x").replace("×", "x"))
    g.db.create_function("fold", 1, str.casefold)
    n = 4 if g.v == "w" else 12
    ordering = {
        "title": "fold(title),id",
        "top": "downloads desc,id desc",
        "new": "id desc",
    }.get(default_order(args.get("c", 0)), "(size='72x14'), id desc")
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
    if "genre" in args:
        title += " / " + sections.resolve(g.db, args["c"], args["genre"])
    folder_url = None
    if "c" in args and cat["layout"] != "flat" and "genre" not in args:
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
        more(
            rows,
            items,
            n,
            {**args, "all": 1} if "all" in request.args or not args else args,
        ),
        "" if items else "Ничего не найдено",
        media_rows={
            url("/f/" + str(r["id"])): r
            for r in items[:n]
            if r["ext"] in ("jpg", "jpeg", "png", "gif", "wbmp", "3gp", "mp4")
        },
        catalog=True,
        folder_url=folder_url,
        logo_grid=bool(items) and all(f["size"] == "72x14" for f in items[:n]),
        cats=cats,
        files=items[:n],
        args=args,
    )


@app.post("/vote/<int:i>")
def vote(i):
    if not g.user:
        abort(403)
    need("select id from files where id=?", i)
    score = request.form.get("score", 0, int)
    if score not in (-1, 1):
        abort(400)
    sql("insert or replace into file_votes values(?,?,?)", i, g.user["id"], score)
    return jump("/f/" + str(i))


def composer_link(f):
    if f["cat"] != 4 or f["ext"] != "mid" or not f["music_dir"]:
        return None
    path = directories.directory(g.db, f["music_dir"])["path"].casefold()
    if "монофони" in path or "monophon" in path:
        return url(f"/f/{f['id']}/nokia")
    return None


@app.get("/f/<int:i>/nokia")
def composer(i):
    f = need("select * from files where id=?", i)
    if not composer_link(f):
        abort(404)
    try:
        score, error = nokia_composer.load(ROOT / f["hash"])
    except OSError:
        abort(404)
    card = url(f"/f/{i}")
    rows = [("К мелодии", card)]
    if not score:
        return page("Код для Nokia", rows, error, back=card)
    guide = one(
        "select id from articles where tag='nokia-composer' order by id limit 1"
    )
    guide_url = url(f"/read/{guide[0]}") if guide else url("/journal")
    if g.v == "w":
        size = 5
        last = (len(score.pairs) - 1) // size
        part = min(last, max(0, request.args.get("p", 0, int)))
        help_page = request.args.get("help") == "1"
        return page(
            "Код Nokia",
            nokia=score,
            nokia_pairs=score.pairs[part * size : (part + 1) * size],
            nokia_position=part * size,
            nokia_help=help_page,
            nokia_guide=guide_url,
            nokia_prev=url(f"/f/{i}/nokia", p=part - 1) if part else None,
            nokia_next=url(f"/f/{i}/nokia", p=part + 1) if part < last else None,
            nokia_toggle=url(
                f"/f/{i}/nokia", p=part, **({} if help_page else {"help": 1})
            ),
            back=card,
        )
    return page(
        "Код для Nokia",
        nokia=score,
        nokia_pairs=score.pairs,
        nokia_title=f["title"],
        nokia_models=nokia_composer.MODELS,
        nokia_guide=guide_url,
        back=card,
    )


@app.get("/f/<int:i>")
def detail(i):
    f = need("select * from files where id=?", i)
    if (
        f["ext"] == "jar"
        and one("select layout from categories where id=?", f["cat"])[0] == "games"
    ):
        return game_detail(f)
    if g.v != "w" and (
        f["ext"] in ("jar", "sis", "sisx", "nth", "sdt", "thm", "utz", "3gp", "mp4")
        or f["cat"] == 6
        or (f["cat"] == 3 and f["ext"] in ("zip", "py"))
    ):
        kind = "app"
        if f["cat"] == 6 or f["ext"] in ("nth", "sdt", "thm", "utz"):
            kind = "theme"
        elif f["ext"] in ("3gp", "mp4"):
            kind = "video"
        photos = [
            asset("/image/" + str(r[0]))
            for r in sql("select id from pictures where file=? order by id limit 8", i)
        ]
        return software(
            f,
            [f],
            f["body"],
            url("/files", c=f["cat"], folder=f["music_dir"])
            if f["music_dir"]
            else url("/files", c=f["cat"]),
            photos,
            request.args.get("shot", 0, int) % max(1, len(photos)),
            kind=kind,
        )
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
    links = [(a, asset(b) if b.startswith(("/d/", "/pic/")) else b) for a, b in links]
    links += star_link("file", i)
    music_back = (
        url("/files", c=f["cat"], folder=f["music_dir"]) if f["music_dir"] else None
    )
    if f["cat"] == 4:
        nokia_url = composer_link(f)
        comments = "/comments/" + str(i)
        up, down = one(
            """select count(case when score=1 then 1 end),count(case when score=-1 then 1 end)
            from file_votes join users on voter=users.id where file=? and not blocked""",
            i,
        )
        links.append((f"Комментарии [{room_count(comments)}]", url(comments)))
        if g.v == "w":
            if nokia_url:
                links.insert(1, ("Код для Nokia", nokia_url))
            links.append(("К мелодиям", music_back or url("/files", c=4)))
        else:
            links = links[1:]
        path = directories.directory(g.db, f["music_dir"])
        return page(
            f["title"],
            links,
            f"{kb(f['bytes'])} · Скачано {f['downloads']} · +{up}/−{down}"
            if g.v == "w"
            else "",
            file=f,
            track=f,
            nokia_url=nokia_url,
            track_path=path["path"],
            positive=up,
            negative=down,
            download_url=asset("/d/" + str(i) + "." + f["ext"]),
            music_back=music_back,
            back=music_back or url("/files", c=4),
        )
    return page(
        f["title"],
        links,
        " · ".join(
            filter(
                None, [f["body"], kb(f["bytes"]), f["size"], f["info"], f["variant"]]
            )
        ),
        file=f,
        music_back=music_back,
        back=music_back or url("/files", c=f["cat"]),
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


@app.get("/theme-preview/<int:i>")
def theme_cover(i):
    f = need(
        "select hash,ext from files where id=? and ext in ('nth','thm','sdt','utz')", i
    )
    image = theme_preview.load(ROOT / f["hash"], f["ext"]).image
    if not image:
        abort(404)
    return Response(image, content_type="image/jpeg")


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
        jar_url = f"{i}.jar"
        if g.user and (
            f["restricted"]
            or one("select restricted from categories where id=?", f["cat"])[0]
        ):
            grant = URLSafeTimedSerializer(app.secret_key, salt="jar").dumps(
                [i, g.user["id"]]
            )
            jar_url += "?grant=" + grant
        return Response(
            s + f"MIDlet-Jar-URL: {jar_url}\r\nMIDlet-Jar-Size: {f['bytes']}\r\n",
            content_type=MIME[ext],
        )
    if ext != f["ext"]:
        abort(404)
    if request.method == "GET":
        sql(
            "update main.files set downloads=downloads+1,last_download=current_timestamp where id=?",
            i,
        )
    return send_file(
        path,
        mimetype=MIME[ext],
        download_name=(
            re.sub(r"[^\w .-]", "_", f["title"])[:50] + "." + ext
            if ext in ("mid", "wav", "mp3", "mmf", "amr", "imy", "rtttl", "3gp")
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
    return page(
        a["title"],
        star_link("article", i),
        note=a["body"],
        illustration=illustration(i),
        back=url("/section/" + str(a["section"])) if a["section"] else url("/journal"),
    )


@app.get("/brand/<name>")
def brand_image(name):
    version = {
        "hd.png": "hd",
        "xd.png": "hd",
        "h.png": "h",
        "x.png": "h",
        "w.wbmp": "w",
    }.get(name)
    if not version:
        abort(404)
    raw = need("select value from settings where key=?", "logo_" + version)[0]
    if name in ("x.png", "xd.png") and request.args.get("fit") == "s60":
        raw = branding.mobile_logo(raw)
    return Response(raw, content_type=MIME["wbmp" if version == "w" else "png"])


@app.get("/preferences")
def preferences():
    return page("Оформление", preferences=True)


@app.get("/counter.png")
def counter():
    n = one("select coalesce(sum(downloads),0) from files")[0]
    image = Image.new("RGB", (88, 31), "#152035")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 87, 30), outline="#667998")
    pen.text((4, 1), "GPRS", fill="#fff287")
    pen.text((40, 1), "TOP DL", fill="#84dfff")
    pen.line((3, 15, 84, 15), fill="#667998")
    pen.text((4, 16), f"DL {n}", fill="white")
    for x, h in enumerate([4, 8, 6, 11]):
        pen.rectangle((66 + x * 5, 28 - h, 68 + x * 5, 28), fill="#8dd948")
    return Response(encode(image, "png"), mimetype="image/png")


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
                ("Вход по паролю (HTTPS)", app.jinja_env.globals["web"] + "/login?v=h"),
                ("Регистрация (HTTPS)", app.jinja_env.globals["web"] + "/register?v=h"),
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


def profile_text(key, text):
    limit = app.jinja_env.globals["fields"][key][1]
    text = " ".join(text.split())
    if not text.isprintable() or len(text) > limit:
        abort(400, "Проверьте длину поля")
    return text


@app.post("/profile")
def profile():
    uid = member()
    if g.v != "h":
        abort(403)
    phone = request.form.get("phone", g.user["phone"])
    if phone and phone not in MODELS:
        abort(400)
    values = [
        profile_text(k, request.form.get(k, g.user[k]))
        for k in ("realname", "city", "status", "interests", "bio")
    ]
    file = request.files.get("photo")
    if file and file.filename:
        try:
            photo = cms.photo(file.read(4 * 1024**2 + 1), 240)
            with Image.open(io.BytesIO(photo)) as img:
                thumb = ImageOps.fit(img, (48, 48), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                thumb.save(out, "JPEG", quality=75)
                mono = encode(
                    ImageOps.autocontrast(thumb.convert("L")).convert("1"), "wbmp"
                )
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            abort(400, "Фото до 4 МиБ и 6 Мп. Выберите JPEG, PNG, GIF или WebP.")
        sql(
            "insert or replace into avatars values(?,?,?,?)",
            uid,
            photo,
            out.getvalue(),
            mono,
        )
    elif request.form.get("clear_photo"):
        sql("delete from avatars where uid=?", uid)
    sql(
        "update users set realname=?,city=?,status=?,interests=?,bio=?,phone=? where id=?",
        *values,
        phone,
        uid,
    )
    return jump(f"/user/{uid}")


@app.get("/avatar/<int:i>/<variant>")
def avatar(i, variant):
    col = {"face.jpg": "photo", "small.jpg": "thumb", "small.wbmp": "mono"}.get(variant)
    if not col:
        abort(404)
    raw = need(
        f"select {col} from avatars join users on uid=id where uid=? and not blocked", i
    )[0]
    return Response(raw, content_type=MIME["wbmp" if col == "mono" else "jpg"])


def card(i):
    return need(
        """select id,name,phone,realname,city,status,interests,bio,
    exists(select 1 from avatars where uid=users.id) photo,
    exists(select 1 from visits where uid=users.id and seen>?) present,
    (select count(*) from posts where author=users.id) written
    from users where id=? and not blocked""",
        time.time() - 300,
        i,
    )


@app.get("/card/<int:i>")
def show_card(i):
    person = card(i)
    lines = [
        label + " · " + person[k]
        for k, (label, _) in app.jinja_env.globals["fields"].items()
        if person[k]
    ]
    if person["phone"]:
        lines.append(person["phone"])
    lines.append(f"Записей · {person['written']}")
    return page(
        person["name"],
        [("Гостевая", url(f"/user/{i}"))],
        "\n".join(lines) if g.v == "w" else "",
        portrait=person,
        back=url(f"/user/{i}"),
    )


@app.route("/profile/<field>", methods=["GET", "POST"])
def edit_field(field):
    uid = member()
    fields = app.jinja_env.globals["fields"]
    if field == "edit":
        return page(
            "Моя анкета",
            [(v[0], url("/profile/" + k)) for k, v in fields.items()]
            + [("Посмотреть", url(f"/card/{uid}"))],
            "Фото и модель телефона — через HTTPS.",
        )
    if field not in fields:
        abort(404)
    label, limit = fields[field]
    if request.method == "POST":
        text = profile_text(field, request.form.get("text", ""))
        sql(f"update users set {field}=? where id=?", "" if text == "-" else text, uid)
        return jump("/profile/edit")
    return page(
        label,
        [("Анкета", url("/profile/edit"))],
        (g.user[field] or "Не указано") + " · Для очистки введите -",
        ("Сохранить", [("text", label)], request.path),
        limit=limit,
    )


@app.get("/people")
def people():
    q = request.args.get("q", "").strip()[:24]
    n = 3 if g.v == "w" else 6
    people = sql(
        "select id,name,city from users where not blocked and instr(login,?) order by id desc limit ? offset ?",
        q.casefold(),
        n + 1,
        offset(),
    ).fetchall()
    return page(
        f"Люди [{one('select count(*) from users where not blocked')[0]}]",
        more(
            [
                (
                    u["name"] + (" · " + u["city"] if u["city"] else ""),
                    url("/user/" + str(u["id"])),
                )
                for u in people[:n]
            ],
            people,
            n,
            {"q": q},
        ),
        "" if people else "Никого не найдено",
        form=("Найти", [("q", "Ник")], "/people"),
        limit=24,
    )


@app.get("/community")
def community():
    return page(
        "Общение", counted(community_menu()), icons=["talk", "talk", "book", "users"]
    )


@app.route("/comments/<int:i>", methods=["GET", "POST"])
@app.route("/guest", methods=["GET", "POST"])
@app.route("/forum", methods=["GET", "POST"])
@app.route("/topic/<int:i>", methods=["GET", "POST"])
@app.route("/user/<int:i>", methods=["GET", "POST"])
def board(i=None):
    room = request.path
    own = False
    person = None
    intro = ""
    title = {"/forum": "Форум", "/guest": "Гостевая клуба"}.get(room)
    comments = room.startswith("/comments/")
    if comments:
        title = "Комментарии · " + need("select title from files where id=?", i)[0][:35]
    if room.startswith("/topic"):
        title = need(
            "select text from posts join users on users.id=author where not blocked and posts.id=? and room='/forum'",
            i,
        )[0]
    if room.startswith("/user"):
        person = card(i)
        title = person["name"] + " · Гостевая"
        if g.v == "w":
            intro = person["bio"]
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
    if comments:
        rows.append(("К файлу", url("/f/" + str(i))))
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
    if person and g.v == "w":
        rows.insert(0, ("Анкета", url(f"/card/{i}")))
    return page(
        f"{title} [{room_count(room)}]",
        more(rows, posts, n, {}),
        intro or ("" if posts or person else "Пока нет записей"),
        form,
        own=own,
        portrait=person,
    )


@app.get("/news-image/<key>")
def news_image(key):
    if not re.fullmatch("[a-f0-9]{32}", key) or one(
        "select 1 from hidden_feeds where kind='news'"
    ):
        abort(404)
    path = feeds.CACHE / (key + ".jpg")
    if not path.is_file():
        abort(404)
    return send_file(path.resolve(), mimetype="image/jpeg")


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
    if kind in feeds.RSS:
        config = channels_config()[kind]
        name, source = config["name"], config["source"]
    doc = feed_data(kind)
    items = doc["items"]
    path = "/feeds/" + kind
    if i is not None:
        if i >= len(items):
            abort(404)
        title, body, link, *pic = items[i]
        rows = [(source, link), (name, url(path))]
        if i + 1 < len(items):
            rows.insert(0, ("Следующая запись", url(path + "/" + str(i + 1))))
        return page(
            title[:70],
            rows,
            body,
            illustration="/news-image/" + pic[0] if pic and pic[0] else None,
        )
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
    "book": ("books", "/books/"),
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
            (
                (f"{g.chat['name']} +{g.new_chat}" if g.chat else "Комнаты чата"),
                url("/chat" if g.chat else "/chat/rooms"),
            ),
            *([("Оформление", url("/preferences"))] if g.v != "w" else []),
            ("Моя анкета", url("/profile/edit") if g.v != "h" else url(f"/user/{uid}")),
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
        portrait=card(uid),
    )


@app.get("/favorites")
def favorites():
    uid = member()
    n = 4 if g.v == "w" else 20
    saved = sql(
        "select kind,target from favorites where owner=? order by rowid desc limit ? offset ?",
        uid,
        n + 1,
        offset(),
    ).fetchall()
    rows = []
    for kind, i in saved[:n]:
        table, path = TARGETS[kind]
        title = need("select title from " + table + " where id=?", i)[0]
        rows.append((title[:55], url(path + str(i))))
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
    if mode == "folders":
        return tree_page(0, "Папки")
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
    elif (folder := request.args.get("folder", type=int)) is not None:
        heading = need(
            "select collection from books where id=? and collection!=''", folder
        )[0]
        where = " where collection=?"
        values = [heading]
        params = {"folder": folder}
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
        order = {
            "author": "book_sort(author),book_sort(title),id",
            "title": "book_sort(title),book_sort(author),id",
            "new": "id desc",
        }.get(
            default_order("books"),
            "book_sort(title),book_sort(author),id" if params else "id desc",
        )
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
        collections = one(
            "select count(distinct collection) from books where collection!=''"
        )[0]
        if collections:
            rows.insert(2, (f"Папки [{collections}]", url("/books", by="folders")))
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
        shelf_start=4 if not params and collections else 3,
    )


@app.get("/books/<int:i>")
def book_card(i):
    book = need("select id,title,author,collection,music_dir from books where id=?", i)
    length = one("select coalesce(sum(length(body)),0) from pages where book=?", i)[0]
    source = one("select annotation,language,year from book_sources where book=?", i)
    formats = [("TXT", asset(f"/books/{i}.txt"))]
    if source:
        formats.append(("FB2", asset(f"/books/{i}.fb2")))
    jar = asset(f"/books/{i}.jar")
    jad = asset(f"/books/{i}.jad")
    parent = (
        url("/books", by="folders", node=book["music_dir"])
        if book["music_dir"]
        else url("/books")
    )
    rows = []
    if g.v == "w":
        rows.extend(("Скачать " + fmt, href) for fmt, href in formats)
        rows.extend([("Приложение с книгой (JAR)", jar), ("Установить через JAD", jad)])
    if book["author"]:
        rows.append(("Книги автора", url("/books", author=i)))
    rows += star_link("book", i)
    rows.append(("К папке" if book["music_dir"] else "В библиотеку", parent))
    return page(
        book["title"][:45] if g.v == "w" else book["title"],
        rows,
        f"{book['author'] or 'Без автора'} · {length} знаков" if g.v == "w" else "",
        book_card=book,
        book_length=length,
        book_source=source,
        book_formats=formats,
        book_jar=jar,
        book_jad=jad,
        back=parent,
    )


@app.get("/books/<int:i>.<ext>")
def book_download(i, ext):
    if ext not in ("jar", "jad", "txt", "fb2"):
        abort(404)
    if ext == "fb2":
        data = need("select fb2 from book_sources where book=?", i)[0]
        return send_file(
            io.BytesIO(data),
            mimetype="application/x-fictionbook+xml",
            as_attachment=True,
            download_name=f"book-{i}.fb2",
        )
    b = need("select * from books where id=?", i)
    if ext == "txt":
        data = "".join(
            row[0] for row in sql("select body from pages where book=? order by num", i)
        ).encode("utf-8")
        return send_file(
            io.BytesIO(data),
            mimetype="text/plain",
            as_attachment=True,
            download_name=f"book-{i}.txt",
        )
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
    need("select 1 from books where id=?", i)
    return redirect(url(f"/books/{i}"), 301)


@app.get("/mark/<int:i>/<int:pos>")
def mark(i, pos):
    return book(i)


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
    if request.method == "GET" and "locations" in request.args:
        return catalog_admin.locations(g.db)
    if request.method == "POST" and "move_files" in request.args:
        try:
            ids = json.loads(request.form.get("files", "[]"))
        except ValueError:
            abort(400, "Проверьте выбор файлов")
        source = None
        if "source" in request.form:
            source = (
                request.form.get("section", type=int),
                request.form.get("source", type=int),
            )
        sql("begin immediate")
        return catalog_admin.relocate(
            g.db,
            ids,
            request.form.get("target_section", type=int),
            request.form.get("target_folder", type=int),
            source,
        )
    if "library" in request.args:
        section = request.args.get("section", 4, int)
        directories.name_for(g.db, section)
        if request.method == "POST":
            return directories.organize(g.db, section)
        return directories.contents(
            g.db,
            request.args.get("mf", 0, int),
            request.args.get("q", "")[:64],
            offset(),
            section,
        )
    if request.method == "GET" and "find" in request.args:
        return cms.find_content(g.db, request.args["find"])
    if "resources" in request.args:
        return metrics.resources(g.db)
    if "music" in request.args and request.method == "POST":
        return music.handle()
    moby.attach(g.db)
    if request.method == "GET" and "translation" in request.args:
        row = need(
            "select result,error from staging.translations where id=?",
            request.args["translation"],
        )
        return dict(row)
    if request.method == "GET" and "preview" in request.args:
        data = need(
            "select data from staging.shots where file=? order by rowid limit 1 offset ?",
            request.args.get("preview", type=int),
            request.args.get("shot", 0, int),
        )
        return Response(data[0], mimetype="image/jpeg")
    fc = request.args.get("fc", 0, int)
    fq = request.args.get("fq", "").strip()[:48]
    where = " from files where (?=0 or cat=?) and instr(fold(title||' '||variant||' '||original_name),?)"
    fx = request.args.get("fx", "")[:8]
    where += " and (?='' or ext=?)"
    fg = request.args.get("fg", "").strip()[:40]
    where += " and (?='' or genre=?)"
    args = (fc, fc, fq.casefold(), fx, fx, fg, fg)
    focus = request.args.get("file_id", type=int)
    if focus:
        where += " and id=?"
        args += (focus,)
    mf = request.args.get("mf", 0, int) if fc else 0
    if mf:
        directories.directory(g.db, mf, fc)
        where += " and music_dir in (with recursive branch(id) as (select ? union all select d.id from music_dirs d join branch b on d.parent=b.id) select id from branch)"
        args += (mf,)
    jc = request.args.get("jc", 1, int)
    jg = request.args.get("jg", "")[:40]
    jq = request.args.get("jq", "").strip()[:48]
    jp = min(10000000, max(0, request.args.get("jp", 0, int)))
    rp = max(0, request.args.get("rp", 0, int))
    jar_where = """ from files where ext='jar' and cat in (select id from categories where layout='games') and (?=0 or cat=?) and (?='' or genre=?)
        and instr(fold(title||' '||info||' '||variant||' '||original_name),?)"""
    jar_args = (jc, jc, jg, jg, jq.casefold())
    g.db.create_function("fold", 1, str.casefold)
    if request.method == "POST":
        op = value("op")
        i = request.form.get("id", type=int)
        if op == "featured_categories":
            selected = set(request.form.getlist("featured"))
            ids = [str(c["id"]) for c in categories() if str(c["id"]) in selected]
            sql(
                "insert or replace into settings values('featured_categories',?)",
                ",".join(ids),
            )
            return redirect("/admin?cv=menu#categories", 303)
        if op == "sorting":
            for section, choices in [
                (c["id"], sections.SORTS) for c in categories()
            ] + [("books", sections.BOOK_SORTS)]:
                key = "sort_" + str(section)
                if key in request.form:
                    order = value(key, 12)
                    if order not in choices:
                        abort(400)
                    sql("insert or replace into settings values(?,?)", key, order)
            return redirect("/admin?cv=sort#categories", 303)
        if op == "subcategory":
            need("select id from categories where id=?", i)
            name = value("name", 40)
            old = request.form.get("old", "").strip()
            if old:
                sql("update files set genre=? where cat=? and genre=?", name, i, old)
                sql("delete from subcategories where cat=? and name=?", i, old)
            sql("insert or ignore into subcategories values(?,?)", i, name)
            return redirect(f"/admin?cv=genres&category={i}#categories", 303)
        if op == "translate":
            return {"id": translations.submit(g.db, value("body", 3000))}
        if op == "moby_text":
            token = value("token", 32)
            item = need(
                "select result from staging.jobs where file=? and token=? and state='ready'",
                i,
                token,
            )
            data = json.loads(item[0])
            data["body"] = value("body", 3000)
            data["replace_body"] = bool(request.form.get("replace_body"))
            sql(
                "update staging.jobs set result=? where file=? and token=?",
                json.dumps(data),
                i,
                token,
            )
            return redirect(
                url("/admin", jc=jc, jg=jg, jq=jq, jp=jp, rp=rp) + "#java", 303
            )
        if op == "moby_key":
            if request.form.get("remove"):
                sql("delete from settings where key='moby_key'")
            else:
                sql(
                    "insert or replace into settings values('moby_key',?)",
                    value("key", 256),
                )
            feeds.export(g.db)
            return redirect("/admin#java", 303)
        if op == "moby_cancel":
            sql("delete from staging.jobs where state='waiting'")
            return redirect("/admin#java", 303)
        if op == "moby_clear":
            moby.clear(g.db, i or None)
            return redirect("/admin#java", 303)
        if op == "moby_publish":
            total = moby.publish(g.db, i or None)
            return redirect(url("/admin", imported=total) + "#java", 303)
        if op == "enrich":
            ids = request.form.getlist("jars", type=int)
            if not 1 <= len(ids) <= 100:
                abort(400, "Отметьте от 1 до 100 JAR")
            for key in ids:
                f = need("select * from files where id=? and ext='jar'", key)
                source = variants.enrich(
                    g.db, key, (ROOT / f["hash"]).read_bytes(), f["variant"]
                )
                results.append(f["title"] + " · " + source)
            return page(
                "Обработка JAR", [("К сборкам", "/admin#java")], "\n".join(results)
            )
        if op == "operator":
            bits = value("bits", 252)
            if not re.fullmatch("[a-f0-9]{252}", bits) or bits == "f" * 252:
                abort(400, "Нарисуйте логотип")
            i = sql(
                "insert into operators(title,bitmap) values(?,?)",
                value("title", 30),
                bytes.fromhex(bits),
            ).lastrowid
            return redirect(url("/admin", logo=i) + "#operators", 303)
        if op == "unlogo":
            sql("delete from operators where id=? and id>400", i)
            return redirect("/admin#operators", 303)
        if op == "gateway":
            logos.configure(g.db, request.form)
            return redirect("/admin#operators", 303)
        if op == "sms_code" and logos.gateway(g.db)["enabled"]:
            phone = value("phone", 16)
            if not re.fullmatch(r"\+[1-9][0-9]{6,14}", phone):
                abort(400, "Укажите номер с кодом страны")
            network = value("network", 6)
            logos.network(network)
            code = secrets.token_hex(6)
            sql(
                "insert into sms_codes values(?,?,?,?)",
                digest(code),
                phone,
                network,
                time.time() + 600,
            )
            return page("Код на 10 минут", [("В редактор", "/admin#operators")], code)
        if op.startswith("chat_"):
            sql("begin immediate")
            chat.administer(op[5:], i, value)
            return redirect("/admin#rooms", 303)
        if op == "remove_avatar":
            sql("delete from avatars where uid=?", i)
            return redirect("/admin#members", 303)
        if op in ("brand", "reset_brand"):
            if op == "reset_brand":
                sql(
                    "delete from settings where key in ('logo_h','logo_x','logo_w','logo_hd','logo_xd')"
                )
            else:
                file = request.files.get("brand")
                if not file:
                    abort(400, "Выберите файл")
                for version, raw in branding.logos(file.read(1024**2 + 1)).items():
                    sql(
                        "insert or replace into settings values(?,?)",
                        "logo_" + version,
                        raw,
                    )
            return redirect("/admin#theme-panel", 303)
        if op in ("wall", "tone"):
            return studios.process(g.db, op)
        if op == "lookup":
            if not one("select 1 from settings where key='moby_key'"):
                abort(400, "Сохраните ключ MobyGames")
            query = "select min(id)" + jar_where
            params = list(jar_args)
            if not request.form.get("all_jars"):
                selected = request.form.getlist("jars", type=int)
                if not 1 <= len(selected) <= 50:
                    abort(400, "Выберите игры")
                query += " and id in (" + ",".join("?" for _ in selected) + ")"
                params.extend(selected)
            selected = sql(
                query + " group by cat,genre,fold(title),publisher(info)", *params
            ).fetchall()
            if not selected:
                abort(400, "В выборке нет игр")
            lookup = request.form.get("query", "").strip()[:100]
            number = request.form.get("moby_id", "").strip().removeprefix("#")
            if number:
                if not re.fullmatch(r"[1-9][0-9]{0,9}", number):
                    abort(400, "Укажите числовой Moby ID")
                lookup = "#" + number
            added = moby.queue(
                g.db,
                [r[0] for r in selected],
                request.form.getlist("fields"),
                lookup,
                bool(request.form.get("overwrite")),
            )
            return redirect(
                url("/admin", jc=jc, jg=jg, jq=jq, jp=jp, added=added) + "#java", 303
            )
        elif op == "city":
            city = value("city")
            if city not in feeds.CITIES:
                abort(400)
            sql("insert or replace into settings values('city',?)", city)
            return redirect("/admin#channels", 303)
        elif op == "menu":
            if i:
                sql(
                    "update menu set name=?, restricted=? where id=?",
                    value("name", 40),
                    cms.access(),
                    i,
                )
            else:
                sql(
                    "insert into menu(name,restricted) values(?,?)",
                    value("name", 40),
                    cms.access(),
                )
        elif op == "dropmenu":
            sql(
                "delete from menu where id=? and not exists(select 1 from articles where section=?)",
                i,
                i,
            )
        elif op in ("article", "revise"):
            section_id = request.form.get("section", type=int) or None
            if section_id:
                need("select id from menu where id=?", section_id)
            pinned = int(bool(request.form.get("pinned")))
            if pinned:
                sql("update articles set pinned=0")
            if op == "article":
                i = sql("insert into articles default values").lastrowid
            sql(
                "update articles set tag=?,title=?,body=?,section=?,restricted=?,pinned=? where id=?",
                value("tag", 24),
                value("title", 62),
                value("body", 5000),
                section_id,
                cms.access(),
                pinned,
                i,
            )
            cms.images(g.db, "article", i)
        elif op == "release":
            sql("begin immediate")
            old = need("select * from files where id=?", i)
            if old["hash"] != request.form.get("expected"):
                abort(400, "Карточка уже обновлена. Откройте её заново.")
            upload = request.files.get("release")
            name = directories.parts_of(upload.filename)[-1] if upload else ""
            ext = old["ext"]
            if (
                ext not in ("jar", "sis", "sisx", "zip")
                or Path(name).suffix.lower() != "." + ext
            ):
                abort(400, "Выберите файл того же формата")
            limit = file_limit(ext)
            raw = upload.read(limit + 1)
            if not raw or len(raw) > limit:
                abort(400, "Проверьте размер файла")
            if add(g.db, old["cat"], name, raw, replace_id=i) == "Дубликат":
                abort(400, "Этот файл уже есть в каталоге")
            if ext == "jar":
                variants.enrich(g.db, i, raw, name)
            else:
                sql(
                    "update files set size=?,models=?,screen_source=?,variant=? where id=?",
                    old["size"],
                    old["models"],
                    old["screen_source"],
                    request.form.get("version", "").strip()[:60]
                    or Path(name).stem[:60],
                    i,
                )
            g.setdefault("removed", []).append(old["hash"])
            return redirect(
                url("/admin", fc=old["cat"], file_id=i, updated=1) + "#manager", 303
            )
        elif op in ("batch", "unpublish", "edit"):
            ids = request.form.getlist("selected", type=int) if op == "batch" else [i]
            command = value("command") if op == "batch" else op
            if op == "batch" and request.form.get("all_filtered"):
                if not (fc or fx or fq or fg) or command not in (
                    "move",
                    "replace",
                    "classify",
                ):
                    abort(400, "Уточните фильтр")
                sql("begin immediate")
                ids = [r[0] for r in sql("select id" + where, *args)]
            elif len(ids) > 24:
                abort(400)
            if not ids:
                abort(400, "Отметьте файлы")
            if command == "replace":
                needle = re.compile(re.escape(value("find", 70)), re.IGNORECASE)
                replacement = request.form.get("replacement", "")
                if len(replacement) > 70 or re.search(r"[\x00-\x1f]", replacement):
                    abort(400, "Проверьте текст замены")
            if command == "move" and request.form.get("destination_folder") is not None:
                c = request.form.get("cat", type=int)
                target = request.form.get("destination_folder", type=int)
                catalog_admin.relocate(g.db, ids, c, target, limit=None)
                return redirect(url("/admin", fc=c, mf=target) + "#library", 303)
            for key in set(ids):
                f = need("select * from files where id=?", key)
                if command == "replace":
                    if not needle.search(f["title"]):
                        continue
                    title = needle.sub(lambda _: replacement, f["title"])
                    title = " ".join(
                        re.sub(r"\[\s*\]|\(\s*\)", "", title).split()
                    ).strip(" -–—·_")
                    if not 1 <= len(title) <= 70:
                        abort(
                            400,
                            "Замена даёт пустое или слишком длинное название. Ничего не изменено.",
                        )
                    sql("update files set title=? where id=?", title, key)
                elif command == "classify":
                    sql(
                        "update files set genre=? where id=?",
                        value("subgroup", 40),
                        key,
                    )
                elif command == "unpublish":
                    cms.unpublish(g.db, key, f["hash"])
                elif command in ("private", "public"):
                    sql(
                        "update files set restricted=? where id=?",
                        int(command == "private"),
                        key,
                    )
                elif command in ("move", "edit"):
                    c = (
                        f["cat"]
                        if command == "edit" and request.form.get("stay")
                        else request.form.get("cat", type=int)
                    )
                    layout = need("select layout from categories where id=?", c)[0]
                    if layout == "games" and f["ext"] != "jar":
                        abort(400, "В раздел игр можно перенести только JAR")
                    size = f["size"]
                    if command == "edit":
                        if f["cat"] == 6 or f["ext"] in (
                            "jar",
                            "sis",
                            "sisx",
                            "zip",
                            "py",
                            "nth",
                            "thm",
                            "sdt",
                            "utz",
                        ):
                            size = (
                                request.form.get("size", size)
                                .strip()
                                .lower()
                                .replace("×", "x")
                                .replace("х", "x")
                            )
                            if size != f["size"] or request.form.get("confirm_screen"):
                                sql("update files set screen_source='' where id=?", key)
                            if size and not re.fullmatch(r"\d{2,4}x\d{2,4}", size):
                                abort(400, "Укажите экран в формате 240x320")
                        sql(
                            "update files set title=?,body=?,restricted=?,genre=?,variant=?,size=? where id=?",
                            value("title", 70),
                            request.form.get("body", "")[:3000],
                            cms.access(),
                            request.form.get("genre", "").strip()[:40] or f["genre"],
                            request.form.get("variant", f["variant"])[:60],
                            size,
                            key,
                        )
                        if "developer" in request.form:
                            sql(
                                "update files set developer=? where id=?",
                                request.form["developer"].strip()[:80],
                                key,
                            )
                        cms.images(g.db, "file", key)
                    sql(
                        "update files set cat=?,models=? where id=?",
                        c,
                        compatible_models(c, f["ext"], size),
                        key,
                    )
                else:
                    abort(400)
            return redirect(
                url(
                    "/admin",
                    p=offset(),
                    fc=request.args.get("fc", ""),
                    fq=request.args.get("fq", "")[:48],
                    fx=fx,
                    mf=mf,
                    fg=fg,
                )
                + "#manager",
                303,
            )
        elif op == "upload":
            kind = request.form.get("kind", 0, type=int)
            if i or kind:
                dest = i or kind
                layout = need("select layout from categories where id=?", dest)[0]
                if kind and dest <= 8 and dest != kind:
                    abort(400, "Выберите раздел для этого типа файлов")
                if not kind and layout == "games":
                    kind = 1
                if (
                    kind == 1
                    and dest != 1
                    and layout != "games"
                    and one("select 1 from files where cat=? and ext!='jar'", dest)
                ):
                    abort(400, "Для игр выберите пустой раздел или раздел с JAR")
                if kind != 1 and layout == "games":
                    abort(400, "Выберите раздел для этого типа файлов")
                if request.form.get("layout"):
                    cms.layout(g.db, dest)
                elif kind == 1:
                    sql("update categories set layout='games' where id=?", dest)
            elif request.form.get("layout"):
                abort(400, "Выберите раздел или вид контента")
            results = import_files(
                g.db,
                request.files.getlist("files"),
                i,
                request.form.get("profile", ""),
                kind,
                request.form.get("genre", "").strip()[:40],
                cms.access(),
                request.form.get("game", "").strip()[:70],
                preserve=bool(request.form.get("preserve")),
                package=bool(request.form.get("package")),
                prefix=request.form.get("prefix", "").strip(),
                from_folders=kind == 4 and request.form.get("layout") == "genres",
            )
        elif op == "theme":
            skin = value("skin")
            if skin not in SKINS:
                abort(400)
            sql("insert or replace into settings values('skin',?)", skin)
            return redirect("/admin#theme-panel", 303)
        elif op in ("books", "move_books"):
            folder = (
                value("collection", 1024)
                if request.form.get("collection", "").strip()
                else ""
            )
            if op == "books":
                results = books.publish(
                    g.db,
                    request.files.getlist("books"),
                    folder,
                    bool(request.form.get("preserve")),
                )
            else:
                ids = request.form.getlist("selected", type=int)
                if not 1 <= len(ids) <= 20:
                    abort(400, "Отметьте книги на странице")
                target = directories.folder(
                    g.db, directories.parts_of(folder) if folder else [], 0
                )
                g.db.executemany(
                    "update books set music_dir=? where id=?",
                    [(target, x) for x in ids],
                )
        elif op == "book":
            sql(
                "update books set title=?,author=? where id=?",
                value("title", 70),
                value("author", 60) if request.form.get("author", "").strip() else "",
                i,
            )
        elif op in ("unbook", "delete_books"):
            selected = request.form.getlist("selected")
            ids = [i] if op == "unbook" else request.form.getlist("selected", type=int)
            if (
                not 1 <= len(ids) <= 20
                or (op == "delete_books" and len(selected) != len(ids))
                or any(key is None or not 0 < key < 2**63 for key in ids)
            ):
                abort(400, "Отметьте книги на странице")
            if not books.unpublish(g.db, ids):
                abort(404, "Одна из книг уже удалена")
        elif op in ("rss", "reset_rss"):
            kind = value("kind")
            if kind not in feeds.RSS:
                abort(400)
            if op == "reset_rss":
                sql("delete from settings where key=?", "rss_" + kind)
            else:
                address = value("url", 400)
                try:
                    host = feeds.validate_url(address).hostname
                except ValueError:
                    abort(400, "Укажите прямой публичный HTTPS-адрес RSS")
                limit = request.form.get("limit", 0, int)
                minutes = request.form.get("minutes", 0, int)
                if not 1 <= limit <= 15 or not 15 <= minutes <= 1440:
                    abort(400, "Проверьте лимиты RSS")
                config = {
                    "name": value("name", 32),
                    "source": host,
                    "url": address,
                    "limit": limit,
                    "minutes": minutes,
                }
                sql(
                    "insert or replace into settings values(?,?)",
                    "rss_" + kind,
                    json.dumps(config),
                )
            feeds.export(g.db)
            return redirect("/admin#channels", 303)
        elif op == "toggle":
            kind = value("kind")
            if kind not in feeds.SOURCES:
                abort(400)
            if not sql("delete from hidden_feeds where kind=?", kind).rowcount:
                sql("insert into hidden_feeds values(?)", kind)
            return redirect("/admin#channels", 303)
        elif op in ["category", "rename"]:
            try:
                name = value("name", 32)
                if op == "category":
                    i = sql("insert into categories(name) values(?)", name).lastrowid
                else:
                    sql("update categories set name=? where id=?", name, i)
                cms.layout(g.db, i)
                sql("update categories set restricted=? where id=?", cms.access(), i)
            except sqlite3.IntegrityError:
                abort(400, "Категория уже есть")
            return redirect("/admin#categories", 303)
        elif op == "drop":
            if i and i > 8:
                sql(
                    "delete from categories where id=? and not exists(select 1 from files where cat=?) and not exists(select 1 from music_dirs where section=?)",
                    i,
                    i,
                    i,
                )
            return redirect("/admin#categories", 303)
        elif op == "discard":
            sql("delete from articles where id=?", i)
            sql("delete from favorites where kind='article' and target=?", i)
        elif op == "block":
            sql("update users set blocked=1-blocked where id=?", i)
            sql("delete from tickets where user=?", i)
        elif op == "remove":
            sql("delete from posts where room='/topic/'||? or id=?", i, i)
            return redirect(
                url("/admin", mp=max(0, request.args.get("mp", 0, int)))
                + "#moderation",
                303,
            )
        else:
            abort(400)
        if op in ("book", "unbook", "move_books", "delete_books"):
            return redirect(
                url(
                    "/admin",
                    bp=request.args.get("bp", 0, int),
                    bc=request.args.get("bc", "")[:1024],
                    bs=request.args.get("bs", "new"),
                    bq=request.args.get("bq", "")[:50],
                )
                + "#manager",
                303,
            )
        if (
            op in ("upload", "books")
            and request.accept_mimetypes.best == "application/json"
        ):
            return {"results": results}
        if op not in ("upload", "books"):
            return redirect(url("/admin", p=offset()), 303)
    bq = request.args.get("bq", "").strip()[:50]
    bp = max(0, request.args.get("bp", 0, int))
    bc = request.args.get("bc", "")[:1024]
    bs = request.args.get("bs", "new")
    sort = {"author": "fold(author),fold(title),id", "title": "fold(title),id"}.get(
        bs, "id desc"
    )
    g.db.create_function("fold", 1, str.casefold)
    admin_categories = categories()
    flow = request.args.get("upload", 0, int)
    if flow not in range(10):
        flow = 0
    # Custom sections share a form with one of the built-in content types.
    dest = request.args.get("dest", type=int)
    target = next((c for c in admin_categories if c["id"] == dest and dest > 8), None)
    if target and target["layout"] == "games" and not flow:
        flow = 1
    if flow == 9 or (target and target["layout"] == "games" and flow != 1):
        target = None
    destination = target["id"] if target else flow
    return page(
        "Управление",
        admin_panel=True,
        featured_categories=featured_categories(),
        category_view=request.args.get("cv", "sections"),
        current_category=next(
            (
                c
                for c in admin_categories
                if c["id"] == request.args.get("category", type=int)
            ),
            admin_categories[0] if admin_categories else None,
        ),
        destination=destination,
        monitor=metrics.report(g.db),
        flow=flow,
        music_sections=music.SECTIONS,
        preset_paths=[
            r[0]
            for r in sql(
                "select path from music_dirs where section=? order by path limit 500",
                destination,
            )
        ]
        if 1 <= flow <= 8
        else [],
        music_tree=directories.children(g.db, mf, fc) if fc else [],
        music_mode=one("select layout from categories where id=4")[0] == "music",
        mf=mf,
        music_node=directories.directory(g.db, mf, fc) if mf else None,
        attached=sql(
            "select id,file from pictures where file in (select id"
            + where
            + " order by id desc limit 24 offset ?) order by id",
            *args,
            offset(),
        ).fetchall(),
        has_key=bool(one("select 1 from settings where key='moby_key'")),
        moby_fields=moby.FIELDS,
        review=moby.summary(g.db, rp),
        latest=sql(
            "select id,title,ext,downloads,bytes from files order by id desc limit 6"
        ).fetchall(),
        storage=one(
            "select count(*) n,coalesce(sum(bytes),0) bytes,coalesce(sum(downloads),0) downloads from files"
        ),
        sizes=studios.SIZES,
        formats=tones.FORMATS,
        fg=fg,
        groups=sections.options(g.db, admin_categories),
        branches=sql(
            "select cat,genre,count(*) n from files group by cat,genre order by fold(genre)"
        ).fetchall(),
        sorts=sections.SORTS,
        book_sorts=sections.BOOK_SORTS,
        orders={
            k: v
            for k, v in sql("select key,value from settings where key glob 'sort_*'")
        },
        jc=jc,
        jar_groups=sql(
            "select genre,count(*) n from files where ext='jar' and cat in (select id from categories where layout='games') and (?=0 or cat=?) group by genre order by fold(genre)",
            jc,
            jc,
        ).fetchall(),
        jg=jg,
        jq=jq,
        jp=jp,
        jar_count=one(
            "select count(*) from (select 1"
            + jar_where
            + " group by cat,genre,fold(title),publisher(info))",
            *jar_args,
        )[0],
        jar_files=one("select count(*)" + jar_where, *jar_args)[0],
        rp=rp,
        jars=sql(
            f"select min(id) id,title,info,{GAME_SCREENS} screens,group_concat(distinct coalesce(nullif(original_name,''),nullif(variant,'')||'.jar')) filenames,genre,preview,cat,ext,count(*) builds"
            + jar_where
            + " group by cat,genre,fold(title),publisher(info) order by fold(title),id limit 50 offset ?",
            *jar_args,
            jp,
        ),
        tree=sql(
            "select cat,ext,count(*) n from files group by cat,ext order by ext"
        ).fetchall(),
        fx=fx,
        stats={
            t: one("select count(*) from " + t)[0]
            for t in ("users", "posts", "articles", "books")
        },
        gateway=logos.gateway(g.db),
        active_logo=one(
            "select * from operators where id=?", request.args.get("logo", type=int)
        ),
        book_mode="bq" in request.args
        or "bp" in request.args
        or request.form.get("op") == "books",
        bc=bc,
        bs=bs,
        collections=sql(
            "select collection,count(*) from books where collection!='' group by collection order by fold(collection)"
        ).fetchall(),
        books_list=sql(
            "select id,title,author,collection from books where (?='' or collection=?) and instr(fold(title||' '||author),?) order by "
            + sort
            + " limit 21 offset ?",
            bc,
            bc,
            bq.casefold(),
            bp,
        ).fetchall(),
        bq=bq,
        bp=bp,
        rss=channels_config(),
        channels=[
            (
                k,
                channels_config().get(k, {}).get("name", v[0]),
                feed_data(k),
                one("select 1 from hidden_feeds where kind=?", k),
            )
            for k, v in feeds.SOURCES.items()
        ],
        articles=sql("select * from articles order by id desc"),
        results=results,
        cats=admin_categories,
        **chat.admin_data(),
        members=sql(
            "select id,name,blocked,exists(select 1 from avatars where uid=users.id) photo from users order by id desc"
        ).fetchall(),
        moderation_page=max(0, request.args.get("mp", 0, int)),
        posts=sql(
            "select posts.*,users.name from posts join users on author=users.id order by posts.id desc limit 40 offset ?",
            max(0, request.args.get("mp", 0, int)),
        ),
        library=sql(
            "select files.*,(select path from music_dirs where id=files.music_dir) music_path"
            + where
            + " order by id desc limit 24 offset ?",
            *args,
            offset(),
        ),
        fc=fc,
        fq=fq,
        sections=sql(
            "select menu.*,count(articles.id) n from menu left join articles on section=menu.id group by menu.id"
        ).fetchall(),
        cities=feeds.CITIES,
        city=one("select value from settings where key='city'"),
        types=CATS,
        start=offset(),
        count=one("select count(*)" + where, *args)[0],
    )


chat.register(app, page, url, jump, member, value, more, offset)

if __name__ == "__main__":
    app.run(port=5050)
