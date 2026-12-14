"""Incremental collection ZIP imports. Paths are catalogue labels only."""

import fcntl
import hashlib
import re
import shutil
import stat
import struct
import tempfile
import time
import zipfile
import zlib
from collections import Counter
from pathlib import Path

from flask import abort, g, request
from werkzeug.exceptions import BadRequest

import collections_map as labels
from catalog import ROOT, add, file_limit
from directories import folder, parts_of
from uploads import classify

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


def scan(archive, section, kind=4):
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
            or m.file_size
            > (
                file_limit(Path(m.filename).suffix[1:].lower())
                if kind in (3, 6)
                else 8 * MIB
            )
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
        if any(p.startswith(".") or p == "__MACOSX" for p in parts) or Path(
            parts[-1]
        ).suffix[1:].lower() not in (FORMATS if kind == 4 else labels.FORMATS[kind]):
            ignored += 1
            continue
        dirs = (
            location(parts, section)
            if kind == 4
            else labels.route(kind, parts, section)
        )
        counts[" / ".join(dirs[:2])] += 1
        tracks.append((m, dirs, parts[-1]))
    if not tracks:
        raise BadRequest(
            "В ZIP нет .mid, .midi или .mmf"
            if kind == 4
            else "В ZIP нет файлов выбранного раздела"
        )
    return tracks, counts, ignored, total


def publish(db, archive, tracks, start, restricted, kind=4):
    if not 0 <= start < len(tracks):
        raise BadRequest("Неверная позиция импорта")
    if not db.in_transaction:
        db.execute("begin immediate")
    folders = {}
    errors = []
    added = duplicates = volume = 0
    for m, dirs, name in tracks[start : start + (600 if kind == 4 else 60)]:
        db.execute("savepoint member")
        try:
            raw = archive.read(m)
            volume += len(raw)
            normalized = name
            if kind == 4:
                normalized = Path(name).stem + (".mid" if dirs[0] == "MIDI" else ".mmf")
            result = add(db, kind, normalized, raw)
            if result == "Дубликат":
                duplicates += 1
            else:
                fid = db.execute("select last_insert_rowid()").fetchone()[0]
                if kind != 4:
                    classify(
                        db,
                        fid,
                        kind,
                        kind,
                        dirs,
                        name,
                        raw,
                        restricted,
                        dirs[0][:40] if dirs else "Прочее",
                    )
                else:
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
            db.execute("rollback to member")
            errors.append(m.filename)
        finally:
            db.execute("release member")
            raw = None
        if volume >= 16 * MIB:
            break
    if added and kind == 4:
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
    kind = request.form.get("kind", 4, int)
    if kind not in (2, 3, 4, 6):
        raise BadRequest("Неизвестный раздел")
    section = request.form.get("section", "").strip()
    prefix = parts_of(section) if section else []
    encoding = request.form.get("encoding", "cp866")
    if encoding not in ("cp866", "cp1251", "utf-8") or len(section) > 1024:
        abort(400)
    with path.open("rb") as file:
        check_directory(file)
        with zipfile.ZipFile(file, metadata_encoding=encoding) as archive:
            tracks, counts, ignored, total = scan(archive, prefix, kind)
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
                raise BadRequest("Недостаточно места для коллекции")
            return publish(
                g.db,
                archive,
                tracks,
                request.form.get("position", -1, int),
                int(bool(request.form.get("restricted"))),
                kind,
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
