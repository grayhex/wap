"""Assemble book MIDlets from preverified code and data only. No Java on the VPS."""

import io
import re
import struct
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path

from werkzeug.exceptions import BadRequest

READER = Path(__file__).parent / "reader"
CHAPTER = re.compile(
    r"^(?:глава|часть|книга|пролог|эпилог|введение|заключение|chapter|part)\b|^[IVXLCDM]+\.?$",
    re.IGNORECASE,
)
_cache = OrderedDict()
_lock = threading.Lock()


def manifest(book):
    # A unique suite name keeps different books and their RMS records separate.
    title = " ".join(book["title"].replace(",", " ").split())
    title = title.encode()[:26].decode(errors="ignore") or "Book"
    name = f"{book['id']} {title}"
    return (
        "Manifest-Version: 1.0\r\n"
        f"MIDlet-Name: {name}\r\n"
        "MIDlet-Vendor: GPRS club\r\n"
        "MIDlet-Version: 1.0.0\r\n"
        f"MIDlet-1: {title}, /icon.png, mdreader.MDReaderMIDlet\r\n"
        "MIDlet-Icon: /icon.png\r\n"
        "MicroEdition-Profile: MIDP-2.0\r\n"
        "MicroEdition-Configuration: CLDC-1.1\r\n"
    )


def string(text):
    data = text.encode("utf-16-be")
    return struct.pack(">H", len(data) // 2) + data


def lines(book, pages):
    yield book["title"]
    if book["author"]:
        yield book["author"]
    yield ""
    pending = ""
    for (part,) in pages:
        pieces = (pending + part).split("\n")
        pending = pieces.pop()
        for line in pieces:
            yield from split_line(line)
        while len(pending) > 420:
            at = boundary(pending)
            yield pending[:at]
            pending = pending[at:]
    if pending:
        yield pending


def boundary(line):
    at = line.rfind(" ", 220, 420)
    return at + 1 if at >= 0 else 420


def split_line(line):
    while len(line) > 420:
        at = boundary(line)
        yield line[:at]
        line = line[at:]
    yield line


def assemble(book, pages):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", allowZip64=False) as jar:

        def put(name, raw):
            jar.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)

        put("META-INF/MANIFEST.MF", (manifest(book) + "\r\n").encode())
        put("META-INF/LICENSE.txt", (READER / "LICENSE").read_bytes())
        put("icon.png", (READER.parent / "static/reader.png").read_bytes())
        with zipfile.ZipFile(READER / "classes.zip") as code:
            for name in code.namelist():
                put(name, code.read(name))
        block = []
        chapters = []
        for index, text in enumerate(lines(book, pages)):
            if index >= 32 * 32000:
                raise BadRequest("Слишком много строк для Java ME")
            if index == 0 or (
                index > 1
                and len(chapters) < 128
                and len(text) <= 96
                and CHAPTER.match(text.strip())
            ):
                chapters.append(struct.pack(">I", index) + string(text))
            block.append(string(text))
            if len(block) == 32:
                put(f"book/{index // 32}", bytes([32]) + b"".join(block))
                block.clear()
        if block:
            put(f"book/{index // 32}", bytes([len(block)]) + b"".join(block))
        put(
            "book/info",
            string(book["title"])
            + struct.pack(">IH", index + 1, len(chapters))
            + b"".join(chapters),
        )
    return out.getvalue()


def build(db, book):
    key = tuple(book[k] for k in ("id", "hash", "author", "title"))
    # Bound the per-worker memory used by concurrent builds and repeat JAD/JAR requests.
    with _lock:
        if key not in _cache:
            data = assemble(
                book,
                db.execute(
                    "select body from pages where book=? order by num", (book["id"],)
                ),
            )
            _cache[key] = data
            while len(_cache) > 3:
                _cache.popitem(last=False)
        _cache.move_to_end(key)
        return _cache[key]
