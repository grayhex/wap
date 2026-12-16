"""Import plain text and FictionBook for file and Java ME downloads."""

import hashlib
import os
import re
import sqlite3
import sys
import zipfile
import zlib
from pathlib import Path

from defusedxml.ElementTree import ParseError, fromstring

import directories


def decode(name, raw):
    path = Path(name)
    title = path.stem
    author = path.parent.name
    pair = re.split(r"\s+[-—–]\s+", title, maxsplit=1)
    if len(pair) == 2:
        author, title = pair
    ext = path.suffix.lower()
    details = {}
    if ext == ".txt":
        try:
            body = raw.decode(
                "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            )
        except UnicodeDecodeError:
            body = raw.decode("cp1251")
    elif ext == ".fb2":
        root = fromstring(raw, forbid_dtd=True)
        if root.tag.split("}")[-1] != "FictionBook":
            raise ValueError
        info = root.find("{*}description/{*}title-info")
        if info is not None:
            annotation = info.find("{*}annotation")
            details = {
                "annotation": " ".join("".join(annotation.itertext()).split())[:1100]
                if annotation is not None
                else "",
                "language": " ".join((info.findtext("{*}lang") or "").split())[:24],
                "year": " ".join(
                    (
                        root.findtext("{*}description/{*}publish-info/{*}year") or ""
                    ).split()
                )[:12],
            }
            title = info.findtext("{*}book-title") or title
            author = (
                ", ".join(
                    " ".join(
                        a.findtext("{*}" + field) or ""
                        for field in (
                            "last-name",
                            "first-name",
                            "middle-name",
                            "nickname",
                        )
                    )
                    for a in info.findall("{*}author")
                )
            ).strip(" ,") or author
        body = "\n\n".join(
            "".join(p.itertext())
            for section in root.findall("{*}body")
            for p in section.iter()
            if p.tag.split("}")[-1] in ("p", "v", "subtitle", "text-author")
        )
    else:
        raise ValueError
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body or re.search(r"[\x00-\x08\x0b-\x1f]", body):
        raise ValueError
    return (
        " ".join(title.split())[:70] or "Без названия",
        " ".join(author.split())[:60],
        body,
        details,
    )


def chunks(body):
    start = 0
    while start < len(body):
        end = start + 210
        if end < len(body):
            space = max(body.rfind(c, start + 110, end) for c in " \n")
            if space != -1:
                end = space + 1
        yield body[start:end]
        start = end


LIMIT = 4 * 1024**2


def publish_one(db, name, stream, collection=""):
    raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        return "Слишком большая книга · " + name
    try:
        title, author, body, details = decode(name, raw)
    except (ValueError, ParseError, LookupError, OverflowError):
        return "Проверьте файл TXT или FB2 · " + name
    # Commit per book so a long batch doesn't hold the SQLite writer lock.
    with db:
        digest = hashlib.sha256(body.encode()).hexdigest()
        is_fb2 = Path(name).suffix.lower() == ".fb2"
        try:
            i = db.execute(
                "insert into books(title,author,hash,collection) values(?,?,?,?)",
                (title, author, digest, collection),
            ).lastrowid
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise
            if is_fb2:
                existing = db.execute(
                    "select id from books where hash=?", (digest,)
                ).fetchone()
                if existing:
                    save_source(db, existing[0], raw, details)
            return "Дубликат · " + title
        if collection:
            target = directories.folder(db, directories.parts_of(collection), 0)
            db.execute("update books set music_dir=? where id=?", (target, i))
        db.executemany(
            "insert into pages values(?,?,?)",
            ((i, n, part) for n, part in enumerate(chunks(body))),
        )
        if is_fb2:
            save_source(db, i, raw, details)
    return "Добавлена книга · " + title


def save_source(db, i, raw, details):
    db.execute(
        """insert into book_sources(book,fb2,annotation,language,year) values(?,?,?,?,?)
        on conflict(book) do nothing""",
        (
            i,
            raw,
            details.get("annotation", ""),
            details.get("language", ""),
            details.get("year", ""),
        ),
    )


def publish(db, uploads, collection="", preserve=False):
    if not 1 <= len(uploads) <= 50:
        return ["Выберите до 50 книг или один ZIP"]
    if sum(f.stream.seek(0, os.SEEK_END) for f in uploads) > 96 * 1024**2:
        return ["За одну загрузку допустимо до 96 МиБ"]
    for upload in uploads:
        upload.stream.seek(0)
    if not any((f.filename or "").lower().endswith(".zip") for f in uploads):
        return [
            publish_one(db, Path(f.filename or "").name, f, collection) for f in uploads
        ]
    if len(uploads) != 1:
        return ["Загрузите ZIP отдельно"]
    results = []
    try:
        with zipfile.ZipFile(uploads[0].stream, metadata_encoding="cp866") as archive:
            if (
                len(archive.filelist) > 1500
                or sum(f.file_size for f in archive.filelist) > 384 * 1024**2
            ):
                return ["В ZIP допустимо до 1500 записей и 384 МиБ после распаковки"]
            for file in archive.filelist:
                path = Path(file.filename.replace("\\", "/"))
                if (
                    file.is_dir()
                    or path.suffix.lower() not in (".txt", ".fb2")
                    or any(p.startswith(".") or p == "__MACOSX" for p in path.parts)
                ):
                    continue
                if (
                    path.is_absolute()
                    or file.flag_bits & 1
                    or file.file_size > LIMIT
                    or file.compress_type not in (0, 8)
                ):
                    results.append("Пропущено · " + file.filename)
                    continue
                with archive.open(file) as entry:
                    destination = collection
                    if preserve and path.parent.parts:
                        destination = "/".join(
                            filter(None, [collection, *path.parent.parts])
                        )
                    results.append(publish_one(db, str(path), entry, destination))
    except (
        zipfile.BadZipFile,
        NotImplementedError,
        OSError,
        zlib.error,
        ValueError,
        EOFError,
    ):
        results.append("Ошибка ZIP. Уже добавленные книги сохранены.")
    return results or ["В архиве не нашлось TXT или FB2"]


def unpublish(db, ids):
    """Delete the selected books as one operation. Cascades remove text and FB2."""
    db.execute("begin immediate")
    selected = [(key,) for key in dict.fromkeys(ids)]
    deleted = db.executemany("delete from books where id=?", selected).rowcount
    if deleted != len(selected):
        db.rollback()
        return False
    db.executemany("delete from favorites where kind='book' and target=?", selected)
    return True


def initial(text):
    text = text.strip(" «»\"“„'").upper()
    if not text:
        return "?"
    if text[0].isdigit():
        return "0-9"
    return text[0] if re.match("[А-ЯЁA-Z]", text) else "#"


def sort_key(text):
    # Unicode puts ё after я. In the catalogue it follows е.
    return text.casefold().strip(" «»\"“„'").replace("ё", "е\uffff")


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve(strict=True)
    db = sqlite3.connect(
        (Path(os.environ["DATA"]) / "signal.db").as_uri() + "?mode=rw",
        uri=True,
        timeout=30,
    )
    db.execute("select id from books limit 1")
    for path in sorted(folder.rglob("*")):
        if (
            path.is_file()
            and not path.is_symlink()
            and not any(p.startswith(".") for p in path.relative_to(folder).parts)
            and path.suffix.lower() in (".txt", ".fb2")
        ):
            with path.open("rb") as stream:
                print(
                    publish_one(db, str(path.relative_to(folder)), stream), flush=True
                )
