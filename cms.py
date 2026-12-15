"""Content rules shared by admin, listings, attachments and direct downloads."""

import hashlib
import hmac
import io
import re
import time

from flask import abort, current_app, g, request
from PIL import Image, ImageOps


def migrate(db):
    db.execute("alter table categories add column layout text default 'standard'")
    db.execute("update categories set layout='games' where id=1")
    for table in ("categories", "files", "articles"):
        db.execute(f"alter table {table} add column restricted integer default 0")
    db.execute("alter table files add column genre text default 'Прочее'")
    db.execute("alter table files add column variant text default ''")
    db.execute(
        "alter table articles add column section integer references menu on delete set null"
    )
    db.execute("alter table articles add column pinned integer default 0")
    db.execute("create table menu(id integer primary key,name text,restricted integer)")
    db.execute(
        "create table pictures(id integer primary key autoincrement,file integer references files on delete cascade,article integer references articles on delete cascade,data blob)"
    )
    db.execute(
        "create table visits(visitor text primary key,uid integer,version text,seen integer)"
    )
    db.execute("pragma user_version=8")


def restrict(db):
    # Connection-local read views cover raw URLs, counts, filters and previews alike.
    db.execute(
        "create temp view categories as select * from main.categories where restricted=0"
    )
    db.execute(
        "create temp view files as select * from main.files where restricted=0 and cat in (select id from temp.categories)"
    )
    db.execute("create temp view menu as select * from main.menu where restricted=0")
    db.execute(
        "create temp view articles as select * from main.articles where restricted=0 and (section is null or section in (select id from temp.menu))"
    )


def online(db):
    now = int(time.time())
    if (
        request.method == "GET"
        and request.endpoint
        and request.endpoint != "admin"
        and not re.search(
            "bot|spider|crawler|python-urllib|wget|healthcheck",
            request.user_agent.string,
            re.IGNORECASE,
        )
    ):
        uid = g.user["id"] if g.user else None
        raw = f"{request.remote_addr}|{request.user_agent.string[:200]}"
        guest = hmac.new(
            current_app.secret_key.encode(), raw.encode(), hashlib.sha256
        ).hexdigest()
        key = "u" + str(uid) if uid else guest
        g.audience = key
        row = db.execute("select seen from visits where visitor=?", (key,)).fetchone()
        if not row or row[0] < now - 30:
            db.execute(
                "delete from visits where seen<=? or visitor=?", (now - 300, guest)
            )
            db.execute(
                "insert or replace into visits values(?,?,?,?)", (key, uid, g.v, now)
            )
    n, u = db.execute(
        "select count(*), count(uid) from visits where seen>?", (now - 300,)
    ).fetchone()
    return f"Онлайн {n} ({u}/{n - u})"


def photo(raw, side=480, *, icon=False):
    if len(raw) > 4 * 1024**2:
        raise ValueError
    try:
        image = Image.open(io.BytesIO(raw))
    except Image.DecompressionBombError as exc:
        raise ValueError from exc
    with image as im:
        if (
            im.format not in ("PNG", "JPEG", "GIF", "WEBP")
            or im.width * im.height > 6000000
        ):
            raise ValueError
        if icon:
            tile = Image.new("RGBA", (16, 16))
            art = ImageOps.contain(
                ImageOps.exif_transpose(im).convert("RGBA"),
                (16, 16),
                Image.Resampling.LANCZOS,
            )
            tile.paste(art, ((16 - art.width) // 2, (16 - art.height) // 2))
            buf = io.BytesIO()
            tile.save(buf, "PNG", optimize=True)
            return buf.getvalue()
        im.thumbnail((side, side))
        buf = io.BytesIO()
        ImageOps.exif_transpose(im).convert("RGB").save(buf, "JPEG", quality=82)
        return buf.getvalue()


def images(db, field, i):
    uploads = [f for f in request.files.getlist("pictures") if f.filename]
    if not uploads and not request.form.get("clear"):
        return
    if len(uploads) > (1 if field == "article" else 8):
        abort(400, "Слишком много изображений")
    db.execute(f"delete from pictures where {field}=?", (i,))
    for f in uploads:
        try:
            data = photo(f.read(4194305), 320 if field == "article" else 480)
        except (OSError, ValueError, Image.DecompressionBombError):
            abort(400, "Проверьте формат и размер изображения")
        db.execute(f"insert into pictures({field},data) values(?,?)", (i, data))


def unpublish(db, key, digest):
    db.execute("delete from files where id=?", (key,))
    db.execute("delete from favorites where kind='file' and target=?", (key,))
    g.setdefault("removed", []).append(digest)


def access():
    return int(bool(request.form.get("restricted")))


def layout(db, i):
    mode = request.form.get("layout", "standard")
    if mode not in ("standard", "flat", "alpha", "games", "genres", "music") or (
        mode == "music" and i != 4
    ):
        abort(400)
    db.execute("update categories set layout=? where id=?", (mode, i))


def find_content(db, query):
    """Bound the quick switcher independently of all full admin reports."""
    text = query.strip()[:48].casefold()
    if len(text) < 2:
        return {"items": []}
    items = []
    for kind, statement in (
        (
            "file",
            """select id,title,ext,cat from files
            where instr(fold(title||' '||original_name),?) order by id desc limit 6""",
        ),
        (
            "book",
            """select id,title,author,0 from books
            where instr(fold(title||' '||author),?) order by id desc limit 4""",
        ),
    ):
        for key, title, hint, cat in db.execute(statement, (text,)):
            items.append(
                {"kind": kind, "id": key, "title": title, "hint": hint, "cat": cat}
            )
    return {"items": items}
