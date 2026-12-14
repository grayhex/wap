"""Incremental MIDI/SMAF ZIP imports. Paths are catalogue labels only."""

import fcntl
import hashlib
import json
import re
import shutil
import stat
import struct
import tempfile
import time
import unicodedata
import zipfile
import zlib
from collections import Counter
from pathlib import Path

from flask import abort, g, request
from werkzeug.exceptions import BadRequest

from catalog import ROOT, add

MIB = 1024**2
MAX_ZIP = 640 * MIB
MAX_EXPANDED = 1024 * MIB
MAX_ENTRIES = 40000
FORMATS = {"mid": "MIDI", "midi": "MIDI", "mmf": "MMF"}
SECTIONS = (
    "По алфавиту",
    "Исполнители",
    "Русская музыка",
    "Поп-музыка",
    "Рок и метал",
    "Кино и сериалы",
    "Рэп и хип-хоп",
    "Клубная и электроника",
    "Мультфильмы",
    "Классика",
    "Игры",
    "Инструментальная",
    "Звонки и SMS",
    "Народная и фолк",
    "Новогодние и рождественские",
    "Восточная и Болливуд",
    "Джаз",
    "Украинская музыка",
)
SPOOL = Path(tempfile.gettempdir())


def migrate(db):
    db.execute("""create table music_dirs(id integer primary key, parent integer not null,
        name text not null,path text not null,unique(parent,name))""")
    db.execute("alter table files add column music_dir integer references music_dirs")
    db.execute("create index by_music_dir on files(music_dir,cat)")
    db.execute("create index files_by_format on files(cat,ext)")


# Resolve counts through the caller's files view, including the guest visibility rules.
def children(db, parent):
    return db.execute(
        """with recursive subtree(root,id) as (
        select id,id from music_dirs where parent=?
        union all select s.root,d.id from subtree s join music_dirs d on d.parent=s.id)
        select d.id,d.name,count(*) n from subtree s join files f on f.music_dir=s.id
        join music_dirs d on d.id=s.root where f.cat=4 group by d.id
        order by fold(d.name)""",
        (parent,),
    ).fetchall()


def folder(db, parts):
    parent = 0
    for n, name in enumerate(parts, 1):
        row = db.execute(
            "select id from music_dirs where parent=? and name=?", (parent, name)
        ).fetchone()
        if row:
            parent = row[0]
        else:
            parent = db.execute(
                "insert into music_dirs(parent,name,path) values(?,?,?)",
                (parent, name, " / ".join(parts[:n])),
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


def location(parts, section):
    name = parts[-1]
    fmt = FORMATS[name.rsplit(".", 1)[-1].lower()]
    dirs = parts[:-1]
    for i, part in enumerate(dirs):
        if part.upper() in ("MIDI", "MID", "MMF"):
            dirs = dirs[i + 1 :]
            break
    if section:
        if dirs[: len(section)] == section:
            dirs = dirs[len(section) :]
        dirs = section + dirs
    return [fmt, *dirs]


def check_directory(file):
    # Bound central-directory allocation before ZipFile parses untrusted metadata.
    length = file.seek(0, 2)
    file.seek(max(0, length - 65577))
    tail = file.read()
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or pos + 22 > len(tail):
        raise BadRequest("Проверьте целостность ZIP")
    disk, start, entries, total, size, offset, comment = struct.unpack_from(
        "<4H2IH", tail, pos + 4
    )
    if (
        disk
        or start
        or (pos >= 20 and tail[pos - 20 : pos - 16] == b"PK\x06\x07")
        or entries != total
        or total > MAX_ENTRIES
        or size > 16 * MIB
        or offset + size + 22 + comment != length
        or pos + 22 + comment != len(tail)
    ):
        raise BadRequest("Нужен обычный однотомный ZIP без ZIP64, до 40 000 записей")


def scan(archive, section):
    if len(archive.infolist()) > MAX_ENTRIES:
        raise BadRequest("В ZIP больше 40 000 записей")
    tracks = []
    total = 0
    counts = Counter()
    ignored = 0
    for m in archive.infolist():
        total += m.file_size
        if (
            total > MAX_EXPANDED
            or m.file_size > 8 * MIB
            or m.file_size > max(65536, 200 * m.compress_size)
            or m.flag_bits & 1
            or m.compress_type not in (0, 8)
            or stat.S_IFMT(m.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)
        ):
            raise BadRequest(
                "Проверьте размер, сжатие и тип записей. Ссылки и шифрование запрещены."
            )
        parts = parts_of(m.orig_filename)
        if m.is_dir():
            continue
        if (
            any(p.startswith(".") or p == "__MACOSX" for p in parts)
            or Path(parts[-1]).suffix[1:].lower() not in FORMATS
        ):
            ignored += 1
            continue
        dirs = location(parts, section)
        counts[" / ".join(dirs[:2])] += 1
        tracks.append((m, dirs, parts[-1]))
    if not tracks:
        raise BadRequest("В ZIP нет .mid, .midi или .mmf")
    return tracks, counts, ignored, total


def publish(db, archive, tracks, start, restricted):
    if not 0 <= start < len(tracks):
        raise BadRequest("Неверная позиция импорта")
    folders = {}
    errors = []
    added = duplicates = volume = 0
    for m, dirs, name in tracks[start : start + 600]:
        try:
            raw = archive.read(m)
            volume += len(raw)
            normalized = Path(name).stem + (".mid" if dirs[0] == "MIDI" else ".mmf")
            result = add(db, 4, normalized, raw)
            if result == "Дубликат":
                duplicates += 1
            else:
                fid = db.execute("select last_insert_rowid()").fetchone()[0]
                key = tuple(dirs)
                if key not in folders:
                    folders[key] = folder(db, dirs)
                db.execute(
                    """update files set music_dir=?,restricted=?,genre=?,original_name=? where id=?""",
                    (
                        folders[key],
                        restricted,
                        dirs[1][:40] if len(dirs) > 1 else "Прочее",
                        name,
                        fid,
                    ),
                )
                added += 1
        except (BadRequest, zipfile.BadZipFile, zlib.error, EOFError):
            errors.append(m.filename)
        if volume >= 16 * MIB:
            break
    if added:
        db.execute("update categories set layout='music' where id=4")
    return {
        "added": added,
        "duplicates": duplicates,
        "errors": errors,
        "position": start + added + duplicates + len(errors),
    }


def transfer():
    # One temporary file per admin session. A new first chunk replaces the old upload.
    token = hashlib.sha256(g.csrf.encode()).hexdigest()
    upload = request.headers.get("X-Upload", "")
    if not re.fullmatch("[a-f0-9]{32}", upload):
        raise BadRequest("Неизвестный архив")
    path = SPOOL / ("gprs-audio-" + token + "-" + upload + ".zip")
    op = request.args.get("op")
    if op == "discard":
        path.unlink(missing_ok=True)
        return {"ok": True}
    if op == "append":
        start = request.args.get("offset", type=int)
        size = request.content_length
        if (
            start is None
            or start < 0
            or not size
            or size > 16 * MIB
            or start + size > MAX_ZIP
        ):
            raise BadRequest("ZIP до 640 МиБ, часть до 16 МиБ")
        if not start:
            for old in SPOOL.glob("gprs-audio-*.zip"):
                if token in old.name or time.time() - old.stat().st_mtime > 86400:
                    old.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            path.touch(mode=0o600, exist_ok=False)
        if not path.exists() or path.stat().st_size != start:
            raise BadRequest("Выберите архив заново")
        if shutil.disk_usage(SPOOL).free < size + 64 * MIB:
            raise BadRequest("Недостаточно места для ZIP")
        with path.open("ab") as f:
            shutil.copyfileobj(request.stream, f, length=256 * 1024)
        return {"offset": path.stat().st_size}
    if op not in ("preview", "publish") or not path.exists():
        raise BadRequest("Загрузите ZIP заново")
    section = request.form.get("section", "").strip()
    prefix = parts_of(section) if section else []
    encoding = request.form.get("encoding", "cp866")
    if encoding not in ("cp866", "cp1251", "utf-8") or len(section) > 160:
        abort(400)
    with path.open("rb") as file:
        check_directory(file)
        with zipfile.ZipFile(file, metadata_encoding=encoding) as archive:
            tracks, counts, ignored, total = scan(archive, prefix)
            if op == "preview":
                return {
                    "count": len(tracks),
                    "ignored": ignored,
                    "bytes": total,
                    "folders": counts.most_common(40),
                    "groups": len(counts),
                    "sample": " / ".join([*tracks[0][1], tracks[0][2]]),
                }
            if shutil.disk_usage(ROOT).free < 64 * MIB:
                raise BadRequest("Недостаточно места для музыки")
            return publish(
                g.db,
                archive,
                tracks,
                request.form.get("position", -1, int),
                int(bool(request.form.get("restricted"))),
            )


def handle():
    # Serialize writes across Gunicorn workers. The browser retries the same batch on failure.
    try:
        with open(__file__, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = transfer()
            g.db.commit()
            return result
    except BlockingIOError:
        return {
            "error": "Уже выполняется загрузка. Повторите через несколько секунд."
        }, 409
    except (
        zipfile.BadZipFile,
        UnicodeError,
        NotImplementedError,
        struct.error,
        EOFError,
        zlib.error,
    ):
        raise BadRequest("Проверьте ZIP, метод сжатия и кодировку имён") from None
    except OSError:
        return {"error": "Ошибка чтения или записи. Проверьте свободное место."}, 507


def directory(db, node):
    if node and not 0 < node < 2**63:
        raise BadRequest("Недопустимый номер папки.")
    if not node:
        return {"id": 0, "name": "Мелодии", "path": "", "parent": 0}
    row = db.execute("select * from music_dirs where id=?", (node,)).fetchone()
    if not row:
        raise BadRequest("Папка не найдена. Обновите список.")
    return dict(row)


def contents(db, node, query, start):
    current = directory(db, node)
    where = """ from files where cat=4 and music_dir is ?
        and instr(fold(title||' '||original_name),?)"""
    args = (node or None, query.casefold())
    total, volume = db.execute("select count(*),sum(bytes)" + where, args).fetchone()
    files = db.execute(
        "select id,title,ext,bytes,restricted"
        + where
        + " order by fold(title),id limit 50 offset ?",
        (*args, start),
    )
    return {
        "current": current,
        "total": total,
        "volume": volume or 0,
        "files": [dict(r) for r in files],
        "dirs": [
            dict(r)
            for r in db.execute(
                "select id,name,parent,path from music_dirs order by fold(name)"
            )
        ],
        "counts": {str(r["id"]): r["n"] for r in children(db, node)},
    }


def rebuild_paths(db):
    db.execute("""with recursive paths(id,path) as (
        select id,name from music_dirs where parent=0 union all
        select d.id,p.path||' / '||d.name from music_dirs d join paths p on d.parent=p.id)
        update music_dirs set path=(select path from paths where paths.id=music_dirs.id)""")


def organize(db):
    """Only direct children of the open folder can be moved in one operation."""
    db.execute("begin immediate")
    node = directory(db, request.form.get("source", -1, int))
    parent = node["id"]
    action = request.form.get("action")
    if action in ("rename", "delete") and not parent:
        raise BadRequest("Корень изменить нельзя.")
    if action == "delete":
        if db.execute(
            "select 1 from music_dirs where parent=? union all select 1 from files where music_dir=? limit 1",
            (parent, parent),
        ).fetchone():
            raise BadRequest("Удалить можно только пустую папку.")
        db.execute("delete from music_dirs where id=?", (parent,))
        return {"ok": True, "parent": node["parent"]}
    if action in ("create", "rename"):
        container = parent if action == "create" else node["parent"]
        name = request.form.get("name", "").strip()
        if (
            not name
            or len(name) > 80
            or len(parts_of(name)) != 1
            or "/" in name
            or "\\" in name
        ):
            raise BadRequest("Укажите одно название до 80 символов без разделителей.")
        name = parts_of(name)[0]
        if db.execute(
            "select 1 from music_dirs where parent=? and name=?", (container, name)
        ).fetchone():
            raise BadRequest("Такая папка уже есть.")
        if action == "rename":
            db.execute("update music_dirs set name=? where id=?", (name, parent))
            rebuild_paths(db)
            return {"ok": True}
        db.execute(
            "insert into music_dirs(parent,name,path) values(?,?,?)",
            (parent, name, (node["path"] + " / " if parent else "") + name),
        )
    elif action == "move":
        target = directory(db, request.form.get("target", -1, int))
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
        ancestor = target
        while ancestor["id"]:
            if ancestor["id"] in dirs:
                raise BadRequest("Нельзя переместить папку в себя или в её подпапку.")
            ancestor = directory(db, ancestor["parent"])
        for i in dirs:
            child = directory(db, i)
            if child["parent"] != parent:
                raise BadRequest("Состав папки изменился. Обновите список.")
            if db.execute(
                "select 1 from music_dirs where parent=? and name=?",
                (dest, child["name"]),
            ).fetchone():
                raise BadRequest(
                    "В месте назначения уже есть папка «" + child["name"] + "»."
                )
            db.execute("update music_dirs set parent=? where id=?", (dest, i))
        if dirs:
            rebuild_paths(db)
        move = "update files set music_dir=? where cat=4 and music_dir is ?"
        if all_files:
            query = request.form.get("q", "")[:64].casefold()
            db.execute(
                move + " and instr(fold(title||' '||original_name),?)",
                (dest or None, parent or None, query),
            )
        elif files:
            changed = db.executemany(
                move + " and id=?", ((dest or None, parent or None, i) for i in files)
            )
            if changed.rowcount != len(files):
                raise BadRequest("Состав папки изменился. Обновите список.")
    else:
        raise BadRequest("Неизвестная операция.")
    db.execute("update categories set layout='music' where id=4")
    return {"ok": True}
