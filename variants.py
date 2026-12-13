"""MGO-compatible Java ME screen hints and isolated archive job queue."""

import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

from PIL import Image
from werkzeug.exceptions import BadRequest

from catalog import ROOT, add, compatible_models, inspect, metadata

SPOOL = Path(os.environ.get("GAME_QUEUE", ROOT / "queue"))
CACHE = Path(os.environ.get("GAME_CACHE", "/index"))
SOURCE = "https://raw.githubusercontent.com/toca-1/new-j2me-software-archive-search/d0775dcca7061a5e64584f03ae18b21a3ca3546f/data"
TARGETS = ("128x160", "176x220", "240x320")
SCREENS = (
    "96x65",
    "128x128",
    "128x160",
    "176x208",
    "176x220",
    "208x208",
    "240x320",
    "320x240",
    "360x640",
)
DIM = re.compile(r"(?<!\d)(\d{2,4})\s*[xх×,]\s*(\d{2,4})(?!\d)", re.IGNORECASE)
PHONES = {
    r"n70|n72|6600|6630": "176x208",
    r"k750|w800|w810": "176x220",
    r"n95|n73|k790|k800|6300": "240x320",
    r"e72|e71": "320x240",
    r"6230i": "208x208",
    r"n97|5800": "360x640",
}


def publisher(info):
    parts = (info or "").split(" · ")
    return parts[1].casefold() if len(parts) > 1 else ""


def key(s):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s).lower()))


def hint(fields, name):
    values = [
        fields.get(k, "")
        for k in (
            "nokia-midlet-original-display-size",
            "semc-screen-size",
            "midxlet-screensize",
            "nokia-midlet-display-size",
        )
    ]
    for stem in ("midlet-screen", "display", "screen"):
        values.append(
            fields.get(stem + "-width", "") + "," + fields.get(stem + "-height", "")
        )
    for text in [*values, name]:
        hits = {"x".join(m) for m in DIM.findall(text)}
        if hits:
            return hits.pop() if len(hits) == 1 else ""
    sizes = {
        v
        for pattern, v in PHONES.items()
        if re.search(
            r"\b(?:" + pattern + r")i?\b", name.replace("_", " "), re.IGNORECASE
        )
    }
    return sizes.pop() if len(sizes) == 1 else ""


def inspect_jar(raw, name):
    with zipfile.ZipFile(io.BytesIO(raw)) as jar:
        if (
            len(jar.filelist) > 2000
            or jar.getinfo("META-INF/MANIFEST.MF").file_size > 32768
        ):
            raise ValueError
        fields = metadata(jar.read("META-INF/MANIFEST.MF"))
        screen = hint(fields, name)
        if not screen:
            sizes = set()
            for item in jar.filelist:
                if item.file_size < 500000 and re.search(
                    r"(splash|title|background|fullscreen).*\.(png|jpg|gif)$",
                    item.filename,
                    re.IGNORECASE,
                ):
                    try:
                        with (
                            jar.open(item) as f,
                            Image.open(io.BytesIO(f.read(4096))) as im,
                        ):
                            size = f"{im.width}x{im.height}"
                            if size in SCREENS:
                                sizes.add(size)
                    except (
                        OSError,
                        Image.DecompressionBombError,
                        zipfile.BadZipFile,
                        RuntimeError,
                        EOFError,
                        zlib.error,
                    ):
                        pass
            if len(sizes) == 1:
                screen = sizes.pop()
    return fields, screen


def identity(fields):
    return key(fields["midlet-name"]), key(fields["midlet-vendor"])


def index_ready():
    return (CACHE / "archive.db").is_file()


def clean(text, n):
    return " ".join(text.split())[:n] if isinstance(text, str) else ""


def load_rejar(db, file):
    """Import the manifest dictionary produced by reJARchiver index.py."""
    if not file:
        raise BadRequest("Выберите JSON")
    raw = file.read(8 * 1024**2 + 1)
    if len(raw) > 8 * 1024**2:
        raise BadRequest("Индекс больше 8 МиБ. Разделите его по коллекциям.")
    try:
        index_data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise BadRequest("Неверный JSON") from exc
    if not isinstance(index_data, dict) or not 1 <= len(index_data) <= 20000:
        raise BadRequest("Ожидается индекс reJARchiver до 20 000 записей")
    for crc, row in index_data.items():
        if not re.fullmatch("[0-9A-Fa-f]{8}", crc) or not isinstance(row, dict):
            raise BadRequest("Ожидаются ключи CRC32")
        paths = row.get("paths")
        if not isinstance(paths, list):
            raise BadRequest("Отсутствуют пути JAR")
        fields = {
            k.lower(): clean(v, 3000) for k, v in row.items() if isinstance(v, str)
        }
        title = key(fields.get("midlet-name", ""))
        vendor = key(fields.get("midlet-vendor", ""))
        version = fields.get("midlet-version", "")
        if not title or not vendor or not version:
            continue
        screens = {hint(fields, clean(p, 512)) for p in paths[:50]} - {""}
        db.execute(
            "insert or replace into rejar values(?,?,?,?,?,?,?)",
            (
                crc.upper(),
                title,
                vendor,
                version,
                screens.pop() if len(screens) == 1 else "",
                fields.get("midlet-genre", "")[:40],
                fields.get("midlet-description", ""),
            ),
        )


def enrich(db, i, raw, name):
    """Fill missing fields only. Never fetch a URL supplied by a JAR or a JSON file."""
    import cms

    f = db.execute("select * from files where id=?", (i,)).fetchone()
    fields, size = inspect_jar(raw, name)
    screen = f["size"] or size
    description = f["body"] or clean(fields.get("midlet-description"), 3000)
    genre = (
        f["genre"]
        if f["genre"] != "Прочее"
        else clean(fields.get("midlet-genre") or fields.get("game-genre"), 40)
    )
    sources = ["JAR"]
    crc = f"{zlib.crc32(raw):08X}"
    match = db.execute(
        "select screen,genre,description from rejar where crc=? and title=? and vendor=? and version=?",
        (crc, *identity(fields), fields["midlet-version"]),
    ).fetchone()
    if match:
        screen = screen or match[0]
        genre = genre or match[1]
        description = description or match[2]
        sources.append("reJARchiver")
    if index_ready():
        try:
            from contextlib import closing

            with closing(
                sqlite3.connect(
                    (CACHE / "archive.db").resolve().as_uri() + "?mode=ro&immutable=1",
                    uri=True,
                )
            ) as index_db:
                exact = index_db.execute(
                    "select filename,titleKey,vendorKey from builds where sha256=?",
                    (f["hash"],),
                ).fetchone()
                if exact:
                    screen = screen or hint({}, exact[0])
                    total = index_db.execute(
                        "select count(*) from builds where titleKey=? and vendorKey=?",
                        exact[1:],
                    ).fetchone()[0]
                    sources.append(f"MGO · SHA-256 · сборок {total}")
        except sqlite3.Error:
            sources.append("индекс MGO недоступен")
    db.execute(
        "update files set size=?,models=?,genre=?,body=? where id=?",
        (
            screen,
            compatible_models(f["cat"], "jar", screen),
            genre or "Прочее",
            description,
            i,
        ),
    )
    if not db.execute("select 1 from pictures where file=?", (i,)).fetchone():
        with zipfile.ZipFile(io.BytesIO(raw)) as jar:
            shots = [
                entry
                for entry in jar.infolist()
                if entry.file_size <= 512000
                and re.search(
                    r"(?:^|/)(?:screenshots?/[^/]+|(?:screenshot|screen|shot)[-_ ]?\d*)\.(?:png|jpe?g|gif|webp)$",
                    entry.filename,
                    re.IGNORECASE,
                )
            ]
            for entry in shots[:4]:
                try:
                    photo = cms.photo(jar.read(entry))
                except (
                    ValueError,
                    OSError,
                    zipfile.BadZipFile,
                    RuntimeError,
                    EOFError,
                    zlib.error,
                ):
                    continue
                db.execute("insert into pictures(file,data) values(?,?)", (i, photo))
                sources.append("скриншот")
    return " · ".join(sources + [screen] if screen else sources)


def candidates(db, job):
    exact = db.execute(
        "select titleKey,vendorKey from builds where sha256=?", (job["hash"],)
    ).fetchone()
    title, vendor = exact or job["identity"]
    if not title or vendor in ("", "unknown"):
        return
    rows = db.execute(
        "select sha256,filename,size,version from builds where titleKey=? and vendorKey=? and size<=8388608 order by size,id",
        (title, vendor),
    )
    unknown = []
    for sha, name, size, version in rows:
        screen = hint({}, name)
        if sha == job["hash"]:
            continue
        if not screen and len(unknown) < 12:
            unknown.append((sha, name, size, "", version))
        if screen in job["targets"]:
            yield sha, name, size, screen, version

    yield from unknown


def write(path, obj):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


def enqueue(db, i, targets):
    f = db.execute("select * from files where id=? and ext='jar'", (i,)).fetchone()
    if not f or not targets or not set(targets) <= set(SCREENS):
        raise BadRequest("Выберите JAR и экраны")
    fields, _ = inspect_jar((ROOT / f["hash"]).read_bytes(), f["variant"])
    known = {
        x[0]
        for x in db.execute(
            "select size from files where cat=? and genre=? and title=? and ext='jar' and publisher(info)=?",
            (f["cat"], f["genre"], f["title"], publisher(f["info"])),
        )
    }
    if not set(targets) - known:
        return 0
    SPOOL.mkdir(parents=True, exist_ok=True)
    folder = SPOOL / str(i)
    folder.mkdir(exist_ok=True)
    if (folder / "request").exists():
        return 0
    write(
        folder / "request",
        {
            "id": i,
            "title": f["title"],
            "hash": f["hash"],
            "identity": identity(fields),
            "targets": sorted(set(targets) - known),
        },
    )
    return 1


def prepare():
    if not index_ready():
        SPOOL.mkdir(parents=True, exist_ok=True)
        (SPOOL / "prepare").touch()


def index():
    path = CACHE / "archive.db"
    if not path.exists():
        write(SPOOL / "status", "Сборка индекса MGO")
        tmp = CACHE / "building.db"
        tmp.unlink(missing_ok=True)
        subprocess.run(
            [
                sys.executable,
                "archive_tools/worker.py",
                "index",
                str(tmp),
                SOURCE,
                "index-v2",
                "817643",
                "621715",
                str(1024**3),
            ],
            timeout=3600,
            check=True,
        )
        tmp.replace(path)
    write(SPOOL / "status", "Индекс MGO готов")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def verify(raw, job, match):
    sha, _name, size, screen, _version = match
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError
    inspect(raw, "jar")
    fields, found = inspect_jar(raw, "")
    if (
        list(identity(fields)) != job["identity"]
        or (found and screen and found != screen)
        or (found or screen) not in job["targets"]
    ):
        raise ValueError
    return found or screen, "JAR" if found else "имя файла"


def run_job(folder, job, db):
    results = []
    done = set()
    failures = 0
    attempts = 0
    for match in candidates(db, job):
        sha, name, size, screen, version = match
        if set(job["targets"]) <= done:
            break
        if screen in done:
            continue
        if attempts >= 12:
            break
        attempts += 1
        tmp = folder / "incoming.jar"
        tmp.unlink(missing_ok=True)
        try:
            subprocess.run(
                [
                    sys.executable,
                    "archive_tools/worker.py",
                    "download",
                    sha,
                    str(tmp),
                    str(CACHE),
                    "8",
                ],
                check=True,
                timeout=75,
            )
            screen, evidence = verify(tmp.read_bytes(), job, match)
            if screen in done:
                continue
            tmp.replace(folder / (sha + ".jar"))
        except subprocess.SubprocessError:
            failures += 1
            continue
        except (
            SyntaxError,
            RuntimeError,
            IndexError,
            EOFError,
            Image.DecompressionBombError,
            OSError,
            ValueError,
            KeyError,
            zipfile.BadZipFile,
            BadRequest,
        ):
            continue
        done.add(screen)
        results.append([sha, name, size, screen, version, evidence])
    tmp = folder / "incoming.jar"
    tmp.unlink(missing_ok=True)
    for file in folder.glob("*.jar"):
        if file.stem not in {row[0] for row in results}:
            file.unlink()
    write(
        folder / "result",
        {"job": job, "results": results, "attempts": attempts, "failures": failures},
    )
    (folder / "request").unlink()


def completed(i):
    folder = SPOOL / str(i)
    if not i or (folder / "request").exists() or not (folder / "result").is_file():
        raise BadRequest("Задание недоступно")
    return folder


def dismiss(i):
    folder = completed(i)
    for jar in folder.glob("*.jar"):
        jar.unlink(missing_ok=True)
    (folder / "result").unlink(missing_ok=True)


def publish(db, i, sha):
    if not re.fullmatch("[a-f0-9]{64}", sha):
        raise BadRequest()
    folder = completed(i)
    data = json.loads((folder / "result").read_text())
    job = data["job"]
    f = db.execute(
        "select * from files where id=? and hash=? and ext='jar'", (i, job["hash"])
    ).fetchone()
    match = next((m for m in data["results"] if m[0] == sha), None)
    if not f or not match or (folder / "request").exists():
        raise BadRequest()
    raw = (folder / (sha + ".jar")).read_bytes()
    verify(raw, job, match[:5])
    result = add(db, f["cat"], sha + ".jar", raw, title=f["title"])
    if result.startswith("Добавлено"):
        db.execute(
            "update files set genre=?,restricted=?,size=?,variant=?,models=? where hash=?",
            (
                f["genre"],
                f["restricted"],
                match[3],
                match[1][:60],
                compatible_models(f["cat"], "jar", match[3]),
                sha,
            ),
        )
    return result


def heartbeat():
    # The worker may be inside a long download or index build.
    while True:
        (SPOOL / "worker").touch()
        time.sleep(20)


def worker_online():
    try:
        return time.time() - (SPOOL / "worker").stat().st_mtime < 65
    except FileNotFoundError:
        return False


def state(db, offset=0):
    status = SPOOL / "status"
    items = []
    pending = []
    finished = []
    if SPOOL.is_dir():
        for folder in SPOOL.iterdir():
            if folder.name.isdigit():
                if (folder / "request").exists():
                    pending.append(folder)
                elif (folder / "result").exists():
                    finished.append(folder)
        ordered = sorted(finished, key=lambda p: int(p.name), reverse=True) + sorted(
            pending
        )
        for folder in ordered[offset : offset + 20]:
            try:
                if (folder / "request").exists():
                    items.append(
                        {
                            "job": json.loads((folder / "request").read_text()),
                            "pending": True,
                        }
                    )
                else:
                    row = json.loads((folder / "result").read_text())
                    for m in row["results"]:
                        m.append(
                            bool(
                                db.execute(
                                    "select 1 from files where hash=?", (m[0],)
                                ).fetchone()
                            )
                        )
                    items.append(row)
            except FileNotFoundError:
                continue
    return {
        "status": json.loads(status.read_text())
        if status.exists()
        else "Ожидаем запуск обработчика archive",
        "online": worker_online(),
        "rows": items,
        "pending": len(pending),
        "total": len(finished) + len(pending),
    }


if __name__ == "__main__":
    SPOOL.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=heartbeat, daemon=True).start()
    while True:
        try:
            requests = sorted(SPOOL.glob("*/request"))
            if requests or (SPOOL / "prepare").exists():
                db = index()
                (SPOOL / "prepare").unlink(missing_ok=True)
                try:
                    for path in requests:
                        run_job(path.parent, json.loads(path.read_text()), db)
                finally:
                    db.close()
        except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError) as exc:
            print(exc, flush=True)
            write(
                SPOOL / "status",
                "Ошибка архива. Повтор через 5 минут, см. журнал archive",
            )
            time.sleep(300)
        time.sleep(5)
