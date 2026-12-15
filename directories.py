"""One isolated folder tree per download category. Section 0 is the book library.

Keep the v17 names and IDs for existing links. Root children use -section
as parent internally to preserve UNIQUE(parent,name) across sections.
The public API always represents a root as 0.
"""

import json
import re
import unicodedata

from flask import request
from werkzeug.exceptions import BadRequest

import collections_map as labels


def migrate(db):
    db.execute("alter table music_dirs add column section integer not null default 4")
    db.execute("update music_dirs set parent=-4 where parent=0")
    db.execute("create index dirs_by_section on music_dirs(section)")
    db.execute("alter table books add column music_dir integer references music_dirs")
    db.execute("create index books_by_folder on books(music_dir)")
    for (name,) in db.execute(
        "select distinct collection from books where collection!=''"
    ).fetchall():
        db.execute(
            "update books set music_dir=? where collection=?",
            (folder(db, [name], 0), name),
        )
    for cat, groups in labels.APPS.items():
        for group in groups:
            folder(db, [group], cat)
    for platform, groups in labels.THEMES.items():
        for group in groups:
            folder(db, [platform, group], 6)
    db.execute("""create trigger reset_folder after update of cat on files
        when new.cat!=old.cat and new.music_dir is not null begin
        update files set music_dir=null where id=new.id; end""")
    db.execute("""create trigger remove_folders after delete on categories begin
        delete from music_dirs where section=old.id; end""")
    db.execute("""create trigger book_path after update of music_dir on books begin
        update books set collection=coalesce((select path from music_dirs where id=new.music_dir),'') where id=new.id; end""")
    db.execute("""create trigger refresh_collection after update of path on music_dirs when new.section=0 begin
        update books set collection=new.path where music_dir=new.id; end""")


def name_for(db, section):
    if section == 0:
        return "Библиотека"
    row = (
        db.execute("select name from categories where id=?", (section,)).fetchone()
        if 0 < section < 2**63
        else None
    )
    if not row:
        raise BadRequest("Нет такого раздела")
    return row[0]


# Resolve counts through the caller's files view, including the guest visibility rules.
def children(db, parent, section=4):
    table = "files" if section else "books"
    condition = "and f.cat=?" if section else ""
    return db.execute(
        f"""with recursive subtree(root,id) as (
        select id,id from music_dirs where parent=? and section=?
        union all select s.root,d.id from subtree s join music_dirs d on d.parent=s.id)
        select d.id,d.name,exists(select 1 from folder_icons i where i.id=d.id) has_icon,count(*) n from subtree s join {table} f on f.music_dir=s.id {condition}
        join music_dirs d on d.id=s.root group by d.id
        order by fold(d.name)""",
        (parent or -section, section, section) if section else (parent, 0),
    ).fetchall()


def folder(db, parts, section=4):
    if not parts:
        return None
    parent = -section
    for n, name in enumerate(parts, 1):
        row = db.execute(
            "select id from music_dirs where parent=? and name=?", (parent, name)
        ).fetchone()
        if row:
            parent = row[0]
        else:
            parent = db.execute(
                "insert into music_dirs(section,parent,name,path) values(?,?,?,?)",
                (section, parent, name, " / ".join(parts[:n])),
            ).lastrowid
    return parent


def parts_of(path):
    path = unicodedata.normalize("NFC", path.replace("\\", "/"))
    parts = [s.strip() for s in path.rstrip("/").split("/")]
    if (
        len(parts) > 14
        or any(not s or s in (".", "..") or len(s) > 255 for s in parts)
        or re.search(r"[:\x00-\x1f]", path)
    ):
        raise BadRequest("Недопустимый путь в ZIP")
    return parts


def directory(db, node, section=4):
    if node and not 0 < node < 2**63:
        raise BadRequest("Недопустимый номер папки.")
    if not node:
        return {"id": 0, "name": name_for(db, section), "path": "", "parent": 0}
    row = db.execute(
        "select * from music_dirs where id=? and section=?", (node, section)
    ).fetchone()
    if not row:
        raise BadRequest("Папка не найдена. Обновите список.")
    return dict(row, parent=max(0, row["parent"]))


def contents(db, node, query, start, section=4):
    current = directory(db, node, section)
    if section:
        where = """ from files where cat=? and music_dir is ?
            and instr(fold(title||' '||original_name),?)"""
        args = (section, node or None, query.casefold())
        columns = "id,title,ext,bytes,restricted,preview"
        size = "sum(bytes)"
    else:
        where = " from books where music_dir is ? and instr(fold(title||' '||author),?)"
        args = (node or None, query.casefold())
        columns = "id,title,author,'' ext,0 restricted"
        size = "0"
    total, volume = db.execute("select count(*)," + size + where, args).fetchone()
    files = db.execute(
        "select " + columns + where + " order by fold(title),id limit 50 offset ?",
        (*args, start),
    )
    return {
        "current": current,
        "total": total,
        "volume": volume or 0,
        "files": [dict(r) for r in files],
        "dirs": [
            dict(r, icon=icon(r["name"], section))
            for r in db.execute(
                "select id,section,name,max(0,parent) parent,path,exists(select 1 from folder_icons i where i.id=music_dirs.id) has_icon from music_dirs where section=? order by fold(name)",
                (section,),
            )
        ],
        "counts": {str(r["id"]): r["n"] for r in children(db, node, section)},
    }


def rebuild_paths(db, section):
    db.execute(
        """with recursive paths(id,path) as (
        select id,name from music_dirs where parent=-? union all
        select d.id,p.path||' / '||d.name from music_dirs d join paths p on d.parent=p.id)
        update music_dirs set path=(select path from paths where paths.id=music_dirs.id) where section=?""",
        (section, section),
    )


def organize(db, section=4):
    """Only direct children of the open folder can be moved in one operation."""
    db.execute("begin immediate")
    node = directory(db, request.form.get("source", -1, int), section)
    parent = node["id"]
    action = request.form.get("action")
    if action == "delete":
        remove(db, node)
        return {"ok": True, "parent": node["parent"]}
    if action == "create":
        save_folder(db, section, node, request.form.get("name"))
    elif action == "rename":
        save_folder(
            db,
            section,
            directory(db, node["parent"], section),
            request.form.get("name"),
            node,
        )
    elif action == "move":
        target = directory(db, request.form.get("target", -1, int), section)
        dest = target["id"]
        if dest == parent:
            raise BadRequest("Выберите другую папку.")

        def ids(key):
            try:
                values = json.loads(request.form.get(key, "[]"))
            except ValueError:
                raise BadRequest("Проверьте выбор.") from None
            if not isinstance(values, list) or any(
                type(i) is not int or not 0 < i < 2**63 for i in values
            ):
                raise BadRequest("Проверьте выбор.")
            return set(values)

        dirs, files = ids("dirs"), ids("files")
        all_files = request.form.get("all") == "1"
        if not (dirs or files or all_files):
            raise BadRequest("Выберите папки или файлы.")
        move_folders(db, section, parent, target, dirs)
        if section:
            move = "update files set music_dir=? where cat=? and music_dir is ?"
            args = (dest or None, section, parent or None)
            field = "original_name"
        else:
            move = "update books set music_dir=? where music_dir is ?"
            args = (dest or None, parent or None)
            field = "author"
        if all_files:
            query = request.form.get("q", "")[:64].casefold()
            db.execute(
                move + f" and instr(fold(title||' '||{field}),?)", (*args, query)
            )
        elif files:
            changed = db.executemany(move + " and id=?", ((*args, i) for i in files))
            if changed.rowcount != len(files):
                raise BadRequest("Состав папки изменился. Обновите список.")
    else:
        raise BadRequest("Неизвестная операция.")
    if section == 4:
        db.execute("update categories set layout='music' where id=4")
    return {"ok": True}


def icon(name, section):
    import sections

    if section == 6 and labels.screen(name):
        return "screen"
    return labels.ICONS.get(name, sections.icon(name, "folder"))


def remove(db, node):
    key = node["id"]
    if not key:
        raise BadRequest("Корень изменить нельзя.")
    if db.execute(
        "select 1 from music_dirs where parent=? union all select 1 from files where music_dir=? union all select 1 from books where music_dir=? limit 1",
        (key, key, key),
    ).fetchone():
        raise BadRequest("Удалить можно только пустую папку.")
    db.execute("delete from music_dirs where id=?", (key,))


def check_parent(db, section, target, dirs):
    ancestor = target
    while ancestor["id"]:
        if ancestor["id"] in dirs:
            raise BadRequest("Нельзя переместить папку в себя или в её подпапку.")
        ancestor = directory(db, ancestor["parent"], section)


def save_folder(db, section, target, name, node=None):
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 80
        or "/" in name
        or "\\" in name
    ):
        raise BadRequest("Укажите одно название до 80 символов без разделителей.")
    name = parts_of(name)[0]
    parent = target["id"] or -section
    key = node["id"] if node else 0
    if node:
        if not key:
            raise BadRequest("Корень изменить нельзя.")
        check_parent(db, section, target, {key})
    if db.execute(
        "select 1 from music_dirs where parent=? and name=? and id!=?",
        (parent, name, key),
    ).fetchone():
        raise BadRequest("Такая папка уже есть.")
    if node:
        db.execute(
            "update music_dirs set parent=?,name=? where id=?", (parent, name, key)
        )
        rebuild_paths(db, section)
        return key
    path = target["path"] + " / " + name if target["id"] else name
    return db.execute(
        "insert into music_dirs(section,parent,name,path) values(?,?,?,?)",
        (section, parent, name, path),
    ).lastrowid


def move_folders(db, section, parent, target, dirs):
    dest = target["id"]
    check_parent(db, section, target, dirs)
    for i in dirs:
        child = directory(db, i, section)
        if child["parent"] != parent:
            raise BadRequest("Состав папки изменился. Обновите список.")
        if db.execute(
            "select 1 from music_dirs where parent=? and name=?",
            (dest or -section, child["name"]),
        ).fetchone():
            raise BadRequest(
                "В месте назначения уже есть папка «" + child["name"] + "»."
            )
        db.execute("update music_dirs set parent=? where id=?", (dest or -section, i))
    if dirs:
        rebuild_paths(db, section)
