"""Bounded administrator imports. Member names are display data, never paths."""

import json
import math
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
import threading
import zipfile
import zlib
from pathlib import Path

from werkzeug.exceptions import BadRequest

import cms
import collections_map as labels
import directories
import variants
from catalog import MIME, add, compatible_models, file_limit

MIB = 1024**2
VIDEO_MEMORY = int(os.getenv("FFMPEG_AS_MB", "1024")) * MIB
_video_slot = threading.Lock()
VIDEO = {
    "mp4": "mov",
    "mov": "mov",
    "3gp": "mov",
    "mkv": "matroska",
    "webm": "matroska",
    "avi": "avi",
}
TYPES = {
    **dict.fromkeys(("mid", "wav", "mp3", "mmf", "rtttl", "imy", "amr"), 4),
    **dict.fromkeys(("png", "jpg", "jpeg", "wbmp"), 5),
    **dict.fromkeys(("thm", "nth", "sdt", "utz"), 6),
    "gif": 7,
    "3gp": 8,
    "mp4": 8,
    "sis": 3,
    "sisx": 3,
    "jad": 2,
    "jar": 2,
}
PROFILES = {
    "qcif": (176, 144, 12, 96, "h263"),
    "small": (128, 96, 10, 52, "h263"),
    "qvga": (320, 240, 15, 144, "mpeg4"),
}


def run_video(command, args, timeout):
    # No shell, inherited credentials, or network protocols. Limit subprocess resources.
    try:
        p = subprocess.run(
            [
                "prlimit",
                f"--as={VIDEO_MEMORY}",
                "--cpu=80",
                "--fsize=9437184",
                "--",
                command,
                "-v",
                "error",
                "-max_alloc",
                "67108864",
                *args,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
            env={"PATH": os.defpath, "OPENBLAS_NUM_THREADS": "1"},
        )
        return p.stdout
    except subprocess.TimeoutExpired as e:
        raise BadRequest("Превышено время обработки") from e
    except OSError as e:
        raise BadRequest("Проверьте установку FFmpeg и prlimit") from e
    except subprocess.CalledProcessError as e:
        raise BadRequest("Не удалось прочитать или преобразовать ролик") from e


def inspect_3gp(raw):
    # Probe a local 3GP container in the same bounded subprocess lane as conversion.
    if len(raw) < 16 or raw[4:8] != b"ftyp":
        raise BadRequest("Нужен готовый файл 3GP")
    if not _video_slot.acquire(blocking=False):
        raise BadRequest("Уже обрабатывается видео. Повторите позже")
    try:
        with tempfile.TemporaryDirectory() as work:
            source = Path(work, "upload.3gp")
            source.write_bytes(raw)
            output = run_video(
                "ffprobe",
                [
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mov",
                    "-of",
                    "json",
                    "-show_entries",
                    "stream=codec_type,codec_name,width,height:format_tags=major_brand",
                    "-i",
                    str(source),
                ],
                10,
            )
        report = json.loads(output)
        brand = report.get("format", {}).get("tags", {}).get("major_brand", "")
        streams = report.get("streams", [])
        video = next(
            (stream for stream in streams if stream.get("codec_type") == "video"), {}
        )
        width, height = video.get("width", 0), video.get("height", 0)
        if not brand.startswith(("3gp", "3gr", "3gs", "3ge", "3gg")) or not (
            0 < width <= 4096 and 0 < height <= 4096 and width * height <= 4096 * 2160
        ):
            raise BadRequest("Нужен контейнер 3GP с видеопотоком")
        codecs = [video.get("codec_name", "").upper()]
        audio = next(
            (stream for stream in streams if stream.get("codec_type") == "audio"), {}
        )
        if audio.get("codec_name"):
            codecs.append(audio["codec_name"].upper())
        return f"{width}x{height}", " · ".join(filter(None, codecs))
    finally:
        _video_slot.release()


def convert(stream, ext, profile):
    # One transcoder per worker. Leave other HTTP threads free for the portal.
    if not _video_slot.acquire(blocking=False):
        raise BadRequest("Уже идёт конвертация. Повторите позже")
    try:
        return _convert(stream, ext, profile)
    finally:
        _video_slot.release()


def _convert(stream, ext, profile):
    if profile not in PROFILES:
        raise BadRequest("Неизвестный профиль 3GP")
    w, h, fps, rate, codec = PROFILES[profile]
    with tempfile.TemporaryDirectory() as work:
        source = Path(work, "original")
        with source.open("wb") as dest:
            while chunk := stream.read(MIB):
                dest.write(chunk)
                if dest.tell() > 96 * MIB:
                    raise BadRequest("Видео больше 96 МиБ")
        src = [
            "-protocol_whitelist",
            "file",
            "-f",
            VIDEO[ext],
            "-threads",
            "1",
            "-i",
            str(source),
        ]
        try:
            meta = json.loads(
                run_video(
                    "ffprobe",
                    [
                        "-of",
                        "json",
                        "-select_streams",
                        "v:0",
                        "-show_entries",
                        "stream=width,height:format=duration",
                        *src,
                    ],
                    10,
                )
            )
            video = meta["streams"][0]
            duration = float(meta["format"]["duration"])
        except (IndexError, ValueError, KeyError) as e:
            raise BadRequest("Нет видеопотока или длительности") from e
        if (
            not math.isfinite(duration)
            or not 0 < duration <= 360
            or video["width"] * video["height"] > 4096 * 2160
        ):
            raise BadRequest("Максимум 6 минут и 4096×2160 пикселей")
        dest = Path(work, "output.3gp")
        vf = f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        run_video(
            "ffmpeg",
            [
                "-nostdin",
                "-filter_threads",
                "1",
                *src,
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-t",
                "360",
                "-vf",
                vf,
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                codec,
                "-b:v",
                f"{rate}k",
                "-threads",
                "1",
                "-c:a",
                "aac",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-b:a",
                "24k",
                "-f",
                "3gp",
                str(dest),
            ],
            90,
        )
        if dest.stat().st_size > 8 * MIB:
            raise BadRequest("Результат больше 8 МиБ. Выберите меньший размер")
        return dest.read_bytes()


def members(stream, packages=False):
    # Preflight the whole directory before accepting any member.
    with zipfile.ZipFile(stream, metadata_encoding="cp866") as z:
        if len(z.filelist) > 1000 or sum(m.file_size for m in z.filelist) > 192 * MIB:
            raise BadRequest("ZIP превышает 1000 записей или 192 МиБ после распаковки")
        for m in z.filelist:
            name = m.orig_filename.replace("\\", "/")
            kind = stat.S_IFMT(m.external_attr >> 16)
            if (
                m.flag_bits & 1
                or name.startswith("/")
                or ":" in name
                or ".." in name.split("/")
                or re.search("[\x00-\x1f]", name)
                or kind not in (0, stat.S_IFDIR, stat.S_IFREG)
                or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or m.file_size
                > (file_limit(Path(name).suffix[1:].lower()) if packages else 8 * MIB)
                or m.file_size > max(65536, m.compress_size * 200)
            ):
                raise BadRequest("Недопустимый путь, тип или размер записи ZIP")
        if z.testzip() is not None:
            raise BadRequest("Повреждённая запись ZIP")
        # Load the applications before their screenshots, descriptions and JADs.
        for m in sorted(
            z.filelist,
            key=lambda m: (
                not m.filename.lower().endswith(".jar"),
                m.filename.lower().endswith(".jad"),
            ),
        ):
            if not m.is_dir():
                name = m.filename.replace("\\", "/").split("/")[-1]
                if name.startswith(".") or (
                    not packages and name.lower().endswith(".zip")
                ):
                    yield name, b""
                else:
                    with z.open(m) as entry:
                        yield (
                            m.filename.replace("\\", "/"),
                            entry.read(file_limit(Path(name).suffix[1:].lower()) + 1),
                        )


def classify(db, i, dest, kind, dirs, name, raw, restricted, genre):
    node = directories.folder(db, dirs, dest)
    ext = Path(name).suffix[1:].lower()
    db.execute(
        "update files set music_dir=?,restricted=?,genre=?,variant=?,original_name=? where id=?",
        (
            node,
            restricted,
            genre or "Прочее",
            Path(name).stem[:60] if ext == "jar" else "",
            name,
            i,
        ),
    )
    if dest == 4 and node:
        db.execute("update categories set layout='music' where id=4")
    if ext == "jar":
        return " · " + variants.enrich(db, i, raw, "/".join([*dirs, name]))
    if kind in (3, 6):
        size = next(
            (
                labels.screen(part)
                for part in reversed([*dirs, name])
                if labels.screen(part)
            ),
            "",
        )
        if size:
            db.execute(
                "update files set size=?,screen_source='path',models=? where id=?",
                (size, compatible_models(kind, ext, size), i),
            )
    return ""


def import_files(
    db,
    files,
    category,
    profile,
    kind=0,
    genre="",
    restricted=0,
    game="",
    from_folders=False,
    preserve=False,
    prefix="",
    package=False,
):
    if kind not in range(9):
        raise BadRequest()

    results = []
    base = directories.parts_of(prefix) if prefix else []
    if package and kind != 3:
        raise BadRequest("ZIP-пакеты доступны в Symbian")
    game_dirs = {}
    sidecars = set()

    def publish(name, raw):
        path = Path(name)
        ext = path.suffix.lower()[1:]
        name = path.name
        folder = path.parent
        grouped = (
            kind == 1
            and len(path.parts) >= 3
            and bool(re.match(r"^\d{2,4}\s*[xх×]\s*\d{2,4}", path.stem, re.IGNORECASE))
        )
        bundle = kind in (1, 2) and len(path.parts) >= 2
        if (
            bundle
            and game_dirs.get(folder)
            and ext in ("jpeg", "jpg", "png", "webp", "txt")
        ):
            target = game_dirs[folder]
            if ext == "txt" and path.stem.lower() in ("description", "описание"):
                try:
                    body = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    body = raw.decode("cp1251", errors="replace")
                db.execute(
                    "update files set body=? where id=?", (body.strip()[:3000], target)
                )
                results.append(name + " — описание")
                return
            if (
                ext != "txt"
                and db.execute(
                    "select count(*) from pictures where file=?", (target,)
                ).fetchone()[0]
                < 8
            ):
                try:
                    data = cms.photo(raw)
                except (ValueError, OSError):
                    results.append(name + " — ошибка изображения")
                    return
                if target not in sidecars:
                    db.execute("delete from pictures where file=?", (target,))
                    sidecars.add(target)
                db.execute(
                    "insert into pictures(file,data) values(?,?)", (target, data)
                )
                results.append(name + " — скриншот")
                return
        if ext == "midi":
            ext = "mid"
            name = path.stem + ".mid"
        if ext in ("jar", "jad") and not (kind or category):
            results.append(name + " — выберите «Java-игры» или «Приложения»")
            return
        dest = category or kind or TYPES.get(ext)
        if (
            kind
            and TYPES.get(ext) != (2 if kind == 1 else kind)
            and ext not in labels.FORMATS.get(kind, ())
        ):
            results.append(name + " — пропущен (другой вид контента)")
            return
        if (
            not dest
            or not raw
            or ext not in MIME
            or (ext == "zip" and kind != 3)
            or len(raw) > file_limit(ext)
        ):
            results.append(name + " — пропущен (формат или размер)")
            return
        try:
            db.execute("savepoint upload")
            title = game or (folder.name if grouped else "")
            result = add(db, dest, name, raw, title=title if ext == "jar" else "")
            if result.startswith("Добавлено"):
                i = db.execute("select last_insert_rowid()").fetchone()[0]
                dirs = (
                    labels.route(kind, directories.parts_of(str(path)), base)
                    if preserve
                    else base
                )
                group = (
                    genre
                    or (folder.name[:40] if from_folders else "")
                    or (
                        folder.parent.name[:40]
                        if grouped
                        else "Обои"
                        if dest == 5
                        else "Прочее"
                    )
                )
                if dirs and kind in (2, 3, 6) and group == "Прочее":
                    group = dirs[0][:40]
                result += classify(
                    db, i, dest, kind, dirs, name, raw, restricted, group
                )
                if ext == "jar" and bundle:
                    if folder not in game_dirs:
                        game_dirs[folder] = i
                    elif not grouped:
                        # No safe way to attach a shared README to unrelated applications.
                        game_dirs[folder] = None
        except (BadRequest, sqlite3.IntegrityError):
            db.execute("rollback to upload")
            result = "Отклонён"
        finally:
            db.execute("release upload")
        results.append(name + " — " + result)

    special = [
        f
        for f in files
        if (f.filename.lower().endswith(".zip") and not package)
        or (profile and Path(f.filename).suffix[1:].lower() in VIDEO)
    ]
    if not files or len(files) > 50 or (special and len(files) != 1):
        raise BadRequest("ZIP или видео для конвертации отправляйте отдельно")
    if (
        not special
        and sum(f.stream.seek(0, 2) for f in files) > (96 if kind == 3 else 32) * MIB
    ):
        raise BadRequest("Пакет больше 96 МиБ" if kind == 3 else "Пакет больше 32 МиБ")
    for f in sorted(files, key=lambda f: f.filename.lower().endswith(".jad")):
        f.stream.seek(0)
        ext = Path(f.filename).suffix.lower()[1:]
        try:
            if ext == "zip" and not package:
                f.stream.seek(0, 2)
                if f.stream.tell() > 96 * MIB:
                    raise BadRequest("ZIP больше 96 МиБ")
                f.stream.seek(0)
                # Atomic archive import on corrupt CRC or excessive expansion.
                db.execute("savepoint batch")
                try:
                    for name, raw in members(f.stream, kind == 3):
                        publish(name, raw)
                except (
                    BadRequest,
                    zipfile.BadZipFile,
                    ValueError,
                    EOFError,
                    zlib.error,
                    NotImplementedError,
                    OSError,
                ) as exc:
                    db.execute("rollback to batch")
                    results.clear()
                    if isinstance(exc, BadRequest):
                        raise
                    raise BadRequest("Повреждённый или неподдерживаемый ZIP") from exc
                finally:
                    db.execute("release batch")
                if not results:
                    results.append("В архиве нет файлов")
            elif profile and ext in VIDEO:
                raw = convert(f.stream, ext, profile)
                publish(Path(f.filename).stem + ".3gp", raw)
            else:
                publish(f.filename, f.read(file_limit(ext) + 1))
        except BadRequest as exc:
            results.append(f.filename + " — " + exc.description)
    return results
