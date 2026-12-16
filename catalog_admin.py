"""Catalogue operations shared by the CMS and the agent API."""

import hashlib
import hmac
import os
import re
from pathlib import PurePosixPath

from flask import Blueprint, abort, g, request, url_for

import books
import cms
import directories
from catalog import add, compatible_models, file_limit
from uploads import inspect_3gp

api = Blueprint("catalog_api", __name__, url_prefix="/api/catalog/v1")

FIELDS = {
    "title": 70,
    "body": 3000,
    "genre": 40,
    "variant": 60,
    "developer": 80,
    "size": 9,
}


VIDEO_UPLOAD_LIMIT = 42 * 1024**2


def number(value, *, root=False):
    if type(value) is not int or not (0 if root else 1) <= value < 2**63:
        abort(400, "Проверьте идентификатор")
    return value


def locations(db):
    return {
        "sections": [
            dict(row)
            for row in db.execute(
                "select id,name,layout,exists(select 1 from section_icons i where i.id=categories.id) has_icon from categories order by id"
            )
        ],
        "folders": [
            dict(row)
            for row in db.execute(
                """select id,section,max(0,parent) parent,name,exists(select 1 from folder_icons i where i.id=music_dirs.id) has_icon
            from music_dirs where section>0 order by fold(name),id"""
            )
        ],
    }


def file_record(db, key):
    row = db.execute(
        """
        select id,cat,music_dir,title,body,ext,bytes,size,screen_source,genre,variant,
               developer,info,original_name,downloads,added,last_download,restricted
        from files where id=?
        """,
        (number(key),),
    ).fetchone()
    if not row:
        abort(404, "Файл не найден")
    result = dict(row)
    result["screenshots"] = [
        f"/image/{pic[0]}"
        for pic in db.execute(
            "select id from pictures where file=? order by id", (key,)
        )
    ]
    return result


def relocate(db, ids, section, folder, source=None, *, limit=500):
    section = number(section)
    folder = number(folder, root=True)
    directories.name_for(db, section)
    directories.directory(db, folder, section)
    if not isinstance(ids, list) or not ids or (limit and len(ids) > limit):
        abort(400, "Выберите от 1 до 500 файлов")
    ids = sorted({number(key) for key in ids})
    layout = db.execute(
        "select layout from categories where id=?", (section,)
    ).fetchone()[0]
    for key in ids:
        row = db.execute(
            """select cat,music_dir,ext,size,files.restricted,
            categories.restricted as category_restricted
            from files join categories on categories.id=files.cat where files.id=?""",
            (key,),
        ).fetchone()
        if not row:
            abort(404, "Файл не найден")
        if source and (row["cat"], row["music_dir"] or 0) != source:
            abort(409, "Файл уже перемещён. Обновите список.")
        if row["cat"] == section:
            continue
        if layout == "games" and row["ext"] != "jar":
            abort(400, "В раздел игр можно перенести только JAR")
        db.execute(
            "update files set cat=?,models=?,restricted=? where id=?",
            (
                section,
                compatible_models(section, row["ext"], row["size"]),
                int(
                    bool(
                        row["restricted"]
                        or (row["cat"] != section and row["category_restricted"])
                    )
                ),
                key,
            ),
        )
    # The category-change trigger clears the old folder. Set the new one afterwards.
    db.executemany(
        "update files set music_dir=? where id=?",
        [(folder or None, key) for key in ids],
    )
    if section == 4 and folder:
        db.execute("update categories set layout='music' where id=4")
    return {"moved": len(ids)}


def authorize():
    secret = os.getenv("CATALOG_API_TOKEN", "")
    prefix, _, supplied = request.headers.get("Authorization", "").partition(" ")
    if not secret:
        abort(404, "API отключён")
    if os.getenv("DOMAIN") and not request.is_secure:
        abort(403, "Используйте HTTPS")
    if prefix.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode(), secret.encode()
    ):
        abort(401, "Нужен токен API")


@api.get("/tree")
def tree():
    return locations(g.db)


@api.get("/files")
def listing():
    limit = max(1, min(100, request.args.get("limit", 30, int)))
    after = number(request.args.get("after", 0, int), root=True)
    terms = request.args.get("q", "").strip()[:80].casefold()
    section = request.args.get("section", type=int)
    folder = request.args.get("folder", type=int)
    sql = """select id,cat,music_dir,title,ext,genre,original_name
        from files where id>? and instr(fold(title||' '||original_name),?)"""
    params = [after, terms]
    if section is not None:
        sql += " and cat=?"
        params.append(number(section))
    if folder is not None:
        if section is None:
            abort(400, "Укажите section вместе с folder")
        directories.directory(g.db, number(folder, root=True), section)
        sql += " and music_dir is ?"
        params.append(folder or None)
    rows = g.db.execute(sql + " order by id limit ?", (*params, limit + 1)).fetchall()
    return {
        "items": [dict(row) for row in rows[:limit]],
        "next_after": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


@api.get("/books")
def list_books():
    limit = max(1, min(100, request.args.get("limit", 30, int)))
    after = number(request.args.get("after", 0, int), root=True)
    terms = request.args.get("q", "").strip()[:80].casefold()
    rows = g.db.execute(
        """select id,title,author,collection,music_dir
        from books where id>? and instr(fold(title||' '||author),?)
        order by id limit ?""",
        (after, terms, limit + 1),
    ).fetchall()
    return {
        "items": [dict(row) for row in rows[:limit]],
        "next_after": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


@api.delete("/books/<int:key>")
def delete_book(key):
    if not books.unpublish(g.db, [number(key)]):
        abort(404, "Книга не найдена")
    return "", 204


@api.post("/videos")
def upload_video():
    if request.mimetype != "multipart/form-data":
        abort(415, "Отправьте multipart/form-data")
    upload = request.files.get("video")
    if upload is None:
        abort(400, "Добавьте файл в поле video")
    name = PurePosixPath((upload.filename or "").replace("\\", "/")).name
    if (
        not name.lower().endswith(".3gp")
        or len(name) > 160
        or re.search(r"[\x00-\x1f]", name)
    ):
        abort(400, "Укажите имя файла с расширением .3gp")
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "").strip()
    genre = request.form.get("genre", "Прочее").strip() or "Прочее"
    if (
        not (1 <= len(title) <= FIELDS["title"])
        or len(body) > FIELDS["body"]
        or len(genre) > FIELDS["genre"]
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", title + body + genre)
    ):
        abort(400, "Проверьте название, описание и категорию ролика")
    folder = number(
        request.form.get("folder", type=int) if "folder" in request.form else 0,
        root=True,
    )
    pictures = request.files.getlist("images")
    if len(pictures) > 8:
        abort(400, "Разрешено до восьми скриншотов")
    limit = file_limit("3gp")
    raw = upload.read(limit + 1)
    if not raw or len(raw) > limit:
        abort(400, "Выберите 3GP до 8 МиБ")
    digest = hashlib.sha256(raw).hexdigest()
    existing = g.db.execute("select id from files where hash=?", (digest,)).fetchone()
    if existing:
        return {"error": "Такой файл уже опубликован", "id": existing[0]}, 409

    size, info = inspect_3gp(raw)
    images = list(dict.fromkeys(decode_image(image) for image in pictures))
    g.db.execute("begin immediate")
    directories.directory(g.db, folder, 8)
    existing = g.db.execute("select id from files where hash=?", (digest,)).fetchone()
    if existing:
        return {"error": "Такой файл уже опубликован", "id": existing[0]}, 409
    add(g.db, 8, name, raw, title, body)
    key = g.db.execute("select id from files where hash=?", (digest,)).fetchone()[0]
    g.db.execute(
        """update files set music_dir=?,original_name=?,size=?,info=?,models=?,genre=?
           where id=?""",
        (
            folder or None,
            name,
            size,
            info,
            compatible_models(8, "3gp", size),
            genre,
            key,
        ),
    )
    g.db.executemany(
        "insert into pictures(file,data) values(?,?)", [(key, data) for data in images]
    )
    return file_record(g.db, key), 201, {"Location": url_for(".entry", key=key)}


@api.delete("/files/<int:key>")
def delete_file(key):
    g.db.execute("begin immediate")
    existing = g.db.execute(
        "select hash from files where id=?", (number(key),)
    ).fetchone()
    if not existing:
        abort(404, "Файл не найден")
    cms.unpublish(g.db, key, existing[0])
    return "", 204


@api.route("/files/<int:key>", methods=["GET", "PATCH"])
def entry(key):
    if request.method == "GET":
        return file_record(g.db, key)
    data = request.get_json()
    if (
        not isinstance(data, dict)
        or not data
        or set(data) - FIELDS.keys() - {"section", "folder"}
    ):
        abort(400, "Проверьте поля запроса")
    g.db.execute("begin immediate")
    current = file_record(g.db, key)
    if "section" in data or "folder" in data:
        relocate(
            g.db, [key], data.get("section", current["cat"]), data.get("folder", 0)
        )
    for name, limit in FIELDS.items():
        if name not in data:
            continue
        value = data[name]
        if (
            not isinstance(value, str)
            or len(value) > limit
            or (name == "title" and not value.strip())
        ):
            abort(400, "Недопустимое значение поля " + name)
        if name == "size":
            value = value.strip().lower().replace("×", "x").replace("х", "x")
            if value and not re.fullmatch(r"\d{2,4}x\d{2,4}", value):
                abort(400, "Укажите экран в формате 240x320")
            g.db.execute(
                "update files set screen_source='',models=? where id=?",
                (
                    compatible_models(
                        data.get("section", current["cat"]), current["ext"], value
                    ),
                    key,
                ),
            )
        g.db.execute(f"update files set {name}=? where id=?", (value.strip(), key))
    return file_record(g.db, key)


@api.post("/files/<int:key>/screenshots")
def screenshot(key):
    upload = request.files.get("image")
    if not upload:
        abort(400, "Добавьте файл в поле image")
    data = decode_image(upload)
    g.db.execute("begin immediate")
    file_record(g.db, key)
    existing = g.db.execute(
        "select id from pictures where file=? and data=?", (key, data)
    ).fetchone()
    if existing:
        return {"url": f"/image/{existing[0]}"}
    if (
        g.db.execute("select count(*) from pictures where file=?", (key,)).fetchone()[0]
        >= 8
    ):
        abort(409, "В карточке уже восемь скриншотов")
    pic = g.db.execute(
        "insert into pictures(file,data) values(?,?)", (key, data)
    ).lastrowid
    return {"url": f"/image/{pic}"}, 201


def decode_image(upload, *, icon=False):
    try:
        return cms.photo(upload.read(4 * 1024**2 + 1), icon=icon)
    except (OSError, ValueError):
        abort(400, "Проверьте формат и размер изображения")


def payload(*fields):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or data.keys() - set(fields):
        abort(400, "Проверьте поля JSON")
    return data


def get_folder(key):
    row = g.db.execute(
        "select id,section,max(0,parent) parent,name,path from music_dirs where id=? and section>0",
        (number(key),),
    ).fetchone()
    if not row:
        abort(404, "Папка не найдена")
    return dict(row)


@api.post("/folders")
@api.patch("/folders/<int:key>")
def write_folder(key=None):
    g.db.execute("begin immediate")
    if key is None:
        data = payload("name", "section", "parent")
        section = number(data.get("section"))
        node = None
    else:
        data = payload("name", "parent")
        node = get_folder(key)
        section = node["section"]
    parent = number(data.get("parent", node["parent"] if node else 0), root=True)
    target = directories.directory(g.db, parent, section)
    key = directories.save_folder(
        g.db, section, target, data.get("name", node["name"] if node else None), node
    )
    if section == 4:
        g.db.execute("update categories set layout='music' where id=4")
    return get_folder(key), 200 if node else 201


@api.delete("/folders/<int:key>")
def delete_folder(key):
    g.db.execute("begin immediate")
    directories.remove(g.db, get_folder(key))
    return "", 204


@api.post("/move")
def move():
    data = payload("section", "source", "target", "files", "folders")
    section = number(data.get("section"))
    source = number(data.get("source"), root=True)
    target = number(data.get("target"), root=True)
    files, folders = data.get("files", []), data.get("folders", [])
    if (
        not isinstance(files, list)
        or not isinstance(folders, list)
        or not 1 <= len(files) + len(folders) <= 500
        or source == target
    ):
        abort(400, "Выберите от 1 до 500 элементов и другую папку")
    ids = {number(i) for i in folders}
    g.db.execute("begin immediate")
    directories.directory(g.db, source, section)
    dest = directories.directory(g.db, target, section)
    directories.move_folders(g.db, section, source, dest, ids)
    count = (
        relocate(g.db, files, section, target, (section, source))["moved"]
        if files
        else 0
    )
    if section == 4:
        g.db.execute("update categories set layout='music' where id=4")
    return {"folders": len(ids), "files": count}


@api.route(
    "/folders/<int:key>/icon", defaults={"folder": True}, methods=["PUT", "DELETE"]
)
@api.route(
    "/sections/<int:key>/icon", defaults={"folder": False}, methods=["PUT", "DELETE"]
)
def icon(key, folder):
    table = "folder_icons" if folder else "section_icons"
    if request.method == "PUT":
        image = request.files.get("image")
        if not image:
            abort(400, "Добавьте файл в поле image")
        data = decode_image(image, icon=True)
    g.db.execute("begin immediate")
    if folder:
        get_folder(key)
    else:
        directories.name_for(g.db, number(key))
    if request.method == "DELETE":
        g.db.execute(f"delete from {table} where id=?", (key,))
        return "", 204
    g.db.execute(f"insert or replace into {table}(id,data) values(?,?)", (key, data))
    return {"url": f"/catalog-icon/{'folders' if folder else 'sections'}/{key}.png"}


@api.post("/sections")
@api.patch("/sections/<int:key>")
def save_section(key=None):
    name = payload("name").get("name")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 32
        or re.search(r"[\x00-\x1f]", name)
    ):
        abort(400, "Укажите название до 32 символов")
    name = name.strip()
    g.db.execute("begin immediate")
    if g.db.execute(
        "select 1 from categories where name=? and id!=?", (name, key or 0)
    ).fetchone():
        abort(409, "Название занято")
    if key is None:
        key = g.db.execute("insert into categories(name) values(?)", (name,)).lastrowid
        return {"id": key, "name": name}, 201
    directories.name_for(g.db, number(key))
    g.db.execute("update categories set name=? where id=?", (name, key))
    return {"id": key, "name": name}


@api.delete("/sections/<int:key>")
def delete_section(key):
    g.db.execute("begin immediate")
    directories.name_for(g.db, number(key))
    if (
        key <= 8
        or g.db.execute(
            "select 1 from files where cat=? union all select 1 from music_dirs where section=? union all select 1 from subcategories where cat=? limit 1",
            (key, key, key),
        ).fetchone()
    ):
        abort(409, "Можно удалить только пустой пользовательский раздел")
    g.db.execute("delete from categories where id=?", (key,))
    return "", 204
