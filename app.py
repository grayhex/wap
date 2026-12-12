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
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from catalog import ARTICLES, CATS, MIME, MODELS, ROOT, SEED, SITES, add, metadata
from logos import ota
from uploads import import_files
from workshop import TOOLS, draw, encode, latin, sms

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
    if g.v == "x" and request.args.get("view") == "1":
        params["view"] = "1"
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
    g.v = request.args.get("v")
    if g.v not in ["w", "x", "h"]:
        g.v = (
            "w"
            if "me45" in ua
            or (
                "vnd.wap.wml" in request.headers.get("Accept", "")
                and "xhtml" not in request.headers.get("Accept", "")
            )
            else "x"
            if re.search("nokia|sonyericsson|series60|midp|wap2", ua)
            else "h"
        )
    g.safe = request.is_secure or not os.getenv("DOMAIN")
    if not g.safe and g.v == "h" and request.endpoint in ("download", "preview"):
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
    if request.path == "/static/wap.wbmp" and r.status_code == 200:
        r.content_type = "image/vnd.wap.wbmp"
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
    if g.v == "w" and len(note) > 260:
        p = max(0, request.args.get("part", 0, int))
        start = p * 260
        if start + 260 < len(note):
            rows = [("Дальше", url(request.path, part=p + 1)), *rows]
        note = note[start : start + 260]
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


@app.get("/")
def home():
    cats = categories()
    links = [
        ("Новости", url("/journal")),
        ("Загрузки", url("/files")),
        ("Новинки", url("/files", sort="new")),
        ("Поиск", url("/search")),
        ("Сервисы", url("/tools")),
        ("Форум", url("/forum")),
        ("Чат", url("/chat")),
        ("Люди", url("/people")),
        ("Сайты", url("/sites")),
    ]
    return page(
        "Сигнал",
        links,
        home=True,
        latest=one("select id,title from articles order by id desc limit 1"),
        groups=sql(
            "select min(id) i,section from links where section!='WAP-сайты' group by section order by i limit 4"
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
        "Мастерская", [(title, url("/tools/" + slug)) for slug, title in TOOLS.items()]
    )


@app.route("/tools/<slug>", methods=["GET", "POST"])
def workshop(slug):
    if slug not in TOOLS:
        abort(404)
    title = TOOLS[slug]
    back = [("Все сервисы", url("/tools"))]
    if slug == "phones":
        return page(
            title,
            [
                (name + " · " + data[0], url("/files", model=name))
                for name, data in MODELS.items()
            ]
            + back,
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
                    item["ext"].upper() + " [" + str(item["n"]) + "]",
                    url("/folders", c=c, ext=item["ext"]),
                )
            )
    else:
        g.db.create_function("initial", 1, initial)
        title += " / " + ext.upper()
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
                    ("Все файлы", url("/files", all=1)),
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
    return page(
        title,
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
        links.append(("Посмотреть", url("/mono/" + str(i))))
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
    return page("WBMP", mono=i)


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
            else f"signal-{i}." + ext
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
        "Журнал",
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
    return page(a["title"], note=a["body"])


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
            "Каталог ссылок",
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
    return page(label, rows + [("К разделам", url("/sites"))], "Внешние ссылки")


@app.route("/login", methods=["GET", "POST"])
@app.route("/register", methods=["GET", "POST"])
def login():
    reg = request.path == "/register"
    if g.v != "h":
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
            note="Получите разовый код в веб-профиле. HTTP открыт. Сеанс 30 мин.",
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
        "Люди",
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
        "Общение",
        [
            (a, url(b))
            for a, b in [
                ("Форум", "/forum"),
                ("Чат", "/chat"),
                ("Участники", "/people"),
            ]
        ],
    )


@app.route("/forum", methods=["GET", "POST"])
@app.route("/chat", methods=["GET", "POST"])
@app.route("/topic/<int:i>", methods=["GET", "POST"])
@app.route("/user/<int:i>", methods=["GET", "POST"])
def board(i=None):
    room = request.path
    own = False
    intro = ""
    title = "Форум" if room == "/forum" else "Чат"
    if room.startswith("/topic"):
        title = need("select text from posts where id=? and room='/forum'", i)[0]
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
    for p in posts[:n]:
        target = (
            "/topic/" + str(p["id"])
            if room == "/forum"
            else "/user/" + str(p["author"])
        )
        rows.append(
            (p["name"] + " · " + p["created"][5:16] + " — " + p["text"], url(target))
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
        title,
        more(rows, posts, n, {}),
        intro or ("" if posts else "Пока нет записей"),
        form,
        own=own,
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
        elif op == "block":
            sql("update users set blocked=1-blocked where id=?", i)
            sql("delete from tickets where user=?", i)
        elif op == "remove":
            sql("delete from posts where room='/topic/'||? or id=?", i, i)
        elif op == "unpublish":
            sql("delete from files where id=?", i)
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
        if op != "upload":
            return redirect(url("/admin", p=offset()), 303)
    return page(
        "Управление",
        admin_panel=True,
        articles=sql("select id,title from articles order by id desc"),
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
