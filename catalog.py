"""Small, local, content-addressed file store. Only administrators can import."""

import hashlib
import io
import os
import stat
import struct
import tarfile
import zipfile
import zlib
from pathlib import Path

from PIL import Image
from werkzeug.exceptions import BadRequest

ROOT = Path(os.getenv("DATA", "data"))
CATS = [
    "Java-игры",
    "Приложения",
    "Symbian",
    "Мелодии",
    "Картинки",
    "Темы",
    "Анимации",
    "Видео",
]
MIME = {
    "jar": "application/java-archive",
    "jad": "text/vnd.sun.j2me.app-descriptor",
    "sis": "application/vnd.symbian.install",
    "sisx": "x-epoc/x-sisx-app",
    "mp3": "audio/mpeg",
    "mid": "audio/midi",
    "wav": "audio/wav",
    "mmf": "application/vnd.smaf",
    "amr": "audio/amr",
    "rtttl": "audio/x-rtttl",
    "imy": "audio/imelody",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "wbmp": "image/vnd.wap.wbmp",
    "thm": "application/vnd.eri.thm",
    "nth": "application/vnd.nok-s40theme",
    "sdt": "application/vnd.siemens.theme",
    "utz": "application/vnd.uiq.thm",
    "zip": "application/zip",
    "mp4": "video/mp4",
    "py": "application/octet-stream",
}
MIME["3gp"] = "video/3gpp"
MODELS = {
    "Alcatel OT 715": ("96x90", "wbmp"),
    "Nokia E72": (
        "320x240",
        "jar jad mid amr mp3 gif png jpg jpeg 3gp mp4 sis sisx py",
    ),
    "Nokia 3310": ("72x14", "otb"),
    "Siemens ME45": ("96x54", "wbmp"),
    "Sony Ericsson K790": (
        "240x320",
        "jar jad mid amr imy mp3 thm gif png jpg jpeg 3gp mp4",
    ),
    "Nokia 6230": ("128x128", "nth jar jad mid amr mp3 gif png jpg jpeg 3gp"),
    "Nokia 5200": ("128x160", "nth jar jad mid amr mp3 gif png jpg jpeg 3gp"),
    "Nokia N70": ("176x208", "jar jad mid amr mp3 gif png jpg jpeg 3gp sis"),
    "Nokia 6300": ("240x320", "nth jar jad mid mp3 gif png jpg jpeg 3gp mp4"),
    "Nokia N73": ("240x320", "jar jad mid mp3 gif png jpg jpeg 3gp mp4 sis sisx py"),
    "Sony Ericsson K750": (
        "176x220",
        "thm jar jad mid amr imy mp3 gif png jpg jpeg 3gp",
    ),
}
SEED = [
    (
        3,
        "dice.py",
        "Кубик D6 · PyS60",
        "Бросок кости на S60 с установленным Python for S60.",
    ),
    (5, "night.wbmp", "Ночь в эфире", "Монохромное изображение для WAP."),
    (4, "bell.mmf", "Перезвон · SMAF", "Четыре секунды, моно, 8 кГц."),
    (4, "bell.mp3", "Перезвон · MP3", "Мелодия входящего сообщения."),
    (8, "air.3gp", "Эфир", "Огни ретранслятора. H.263, без звука."),
    (6, "gprs-club.thm", "Сумерки · SE", "Экспериментальная тема Sony Ericsson 4.5."),
    (5, "fog.jpg", "Серебряный туман", "Чёрно-белый пейзаж для экрана 176x220."),
    (2, "Counter.jar", "Счётчик", "Плюс один по нажатию. Reset сбрасывает результат."),
    (7, "radio.gif", "Маяк", "Анимация с падающей звездой."),
    (4, "bell.mid", "Перезвон", "Колокольчики для полифонического звонка."),
    (
        1,
        "Guess.jar",
        "Угадай число",
        "Загадано число от 1 до 99. Введите ответ и нажмите OK. Знак подскажет, куда двигаться.",
    ),
    (5, "dusk.png", "Закат над озером", "Пиксельный пейзаж для заставки телефона."),
]
ARTICLES = [
    (
        "Инструкция",
        "Как запустить Java-игру с карты памяти",
        "Скачайте JAR и перенесите его по Bluetooth или на карту. На K790 откройте «Диспетчер файлов» → «Прочее», выберите файл и папку «Игры». Если телефон просит дескриптор, откройте JAD прямо с телефона. Откажитесь от установки, если простая игра требует платных SMS.",
    ),
    (
        "Памятка",
        "Разрешение экрана и размер обоев",
        "У K750 экран 176×220, у K790 — 240×320. Пропорции различаются. При переносе картинки с K790 на K750 сначала обрежьте её до 240×300 и только потом уменьшите до 176×220. Так круг останется кругом.",
    ),
    (
        "Новости",
        "Nokia 3210 вернулась через 25 лет",
        "В мае 2024 года HMD выпустила обновлённую Nokia 3210 с 4G, USB-C и «Змейкой». В отличие от модели 1999 года, у неё цветной экран и камера. При выборе файлов сверяйте именно поколение устройства. Источник — страница Nokia 3210 на hmd.com.",
    ),
]


def check(ok):
    if not ok:
        raise BadRequest("Формат повреждён или не поддерживается")


def metadata(raw):
    check(len(raw) <= 32768)
    text = raw.decode("utf8").replace("\r", "").replace("\n ", "")
    fields = {}
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if sep:
            fields[key.lower()] = val.strip()
    for k in ["midlet-name", "midlet-vendor", "midlet-version"]:
        check(0 < len(fields.get(k, "")) <= 100)
    return fields


def file_limit(ext):
    return (64 if ext in ("sis", "sisx", "zip") else 8) * 1024**2


def check_package(raw, ext):
    # Check names, limits and CRC without extracting packages to disk.
    check(raw.startswith(b"PK\x03\x04"))
    tail = raw[-65557:]
    pos = tail.rfind(b"PK\x05\x06")
    check(
        pos >= 0
        and pos + 22 <= len(tail)
        and tail[pos - 20 : pos - 16] != b"PK\x06\x07"
    )
    check(
        struct.unpack_from("<H", tail, pos + 10)[0] <= 4000
        and struct.unpack_from("<I", tail, pos + 12)[0] <= 2 * 1024**2
    )
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        check(
            len(archive.filelist) <= 4000
            and sum(i.file_size for i in archive.filelist) <= 192 * 1024**2
        )
        names = set()
        for item in archive.filelist:
            path = item.orig_filename.replace("\\", "/")
            check(
                not item.flag_bits & 1
                and not path.startswith("/")
                and ":" not in path
                and ".." not in path.split("/")
                and "\0" not in path
                and stat.S_IFMT(item.external_attr >> 16)
                in (0, stat.S_IFREG, stat.S_IFDIR)
            )
            if not item.is_dir():
                names.add(Path(path).name.casefold())
        check(names and all(item.compress_type in (0, 8) for item in archive.filelist))
        check(archive.testzip() is None)
        if ext == "nth":
            check("theme_descriptor.xml" in names or "theme.xml" in names)
        if ext == "utz":
            check(any(n.endswith((".xml", ".mbm", ".mif", ".skn")) for n in names))
        if ext == "sdt":
            check(
                any(n.endswith((".stc", ".col", ".xml", ".skt", ".scs")) for n in names)
            )


def inspect(raw, ext):
    check(raw and len(raw) <= file_limit(ext) and ext in MIME)
    pic = None
    size = ""
    info = ""
    if ext in ("png", "jpg", "jpeg", "gif"):
        pic = Image.open(io.BytesIO(raw))
        check(
            pic.format == {"jpg": "JPEG"}.get(ext, ext.upper())
            and pic.width * pic.height <= 6000000
        )
        size = f"{pic.width}x{pic.height}"
    elif ext == "wbmp":
        check(
            raw[:2] == b"\0\0"
            and 0 < raw[2] < 128
            and 0 < raw[3] < 128
            and len(raw) == 4 + ((raw[2] + 7) // 8) * raw[3]
        )
        pic = Image.frombytes("1", (raw[2], raw[3]), raw[4:])
        size = f"{pic.width}x{pic.height}"
    elif ext in ("jar", "jad"):
        if ext == "jar":
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                check(
                    len(z.filelist) < 2000
                    and sum(f.file_size for f in z.filelist) <= 32 * 1024**2
                )
                check(
                    all(item.compress_type in (0, 8) for item in z.filelist)
                    and z.testzip() is None
                )
                manifest = z.getinfo("META-INF/MANIFEST.MF")
                check(
                    manifest.file_size <= 32768
                    and any(n.endswith(".class") for n in z.namelist())
                )
                fields = metadata(z.read(manifest))
                icon = (
                    fields.get("midlet-icon")
                    or (fields.get("midlet-1", "") + ",").split(",")[1].strip()
                )
                if icon and icon.lstrip("/") in z.namelist():
                    item = z.getinfo(icon.lstrip("/"))
                    check(item.file_size <= 256000)
                    pic = Image.open(io.BytesIO(z.read(item)))
        else:
            fields = metadata(raw)
            check(fields.get("midlet-jar-size", "").isdigit())
        info = " · ".join(
            fields[k]
            for k in [
                "midlet-name",
                "midlet-vendor",
                "midlet-version",
                "microedition-profile",
                "microedition-configuration",
            ]
            if k in fields
        )[:320]
    elif ext == "wav":
        import wave

        try:
            with wave.open(io.BytesIO(raw)) as sound:
                check(0 < sound.getnframes() and sound.getnchannels() <= 8)
        except wave.Error as exc:
            raise BadRequest("Проверьте PCM WAV") from exc
    elif ext == "mid":
        check(raw[:4] == b"MThd" and len(raw) >= 22)
        length, kind, count, division = struct.unpack(">IHHH", raw[4:14])
        check(length >= 6 and kind <= 2 and 0 < count <= 256 and division != 0)
        pos = 8 + length
        for _ in range(count):
            check(raw[pos : pos + 4] == b"MTrk")
            chunk = int.from_bytes(raw[pos + 4 : pos + 8])
            pos += 8 + chunk
            check(chunk >= 4 and pos <= len(raw))
        info = f"MIDI {kind} · дорожек {count}"
    elif ext == "rtttl":
        check(raw.startswith(b"GPRSclub:d=") and len(raw) < 65536)
    elif ext == "imy":
        check(
            raw.startswith(b"BEGIN:IMELODY") and raw.rstrip().endswith(b"END:IMELODY")
        )
    elif ext == "amr":
        check(raw.startswith(b"#!AMR\n") and len(raw) > 6)
    elif ext in ("nth", "sdt", "utz", "zip"):
        check_package(raw, ext)
        info = {
            "nth": "Nokia Series 40",
            "sdt": "Siemens",
            "utz": "Sony Ericsson UIQ",
            "zip": "Пакет Symbian · ZIP",
        }[ext]
    elif ext in ("sis", "sisx"):
        modern = raw.startswith(bytes.fromhex("7a1a2010"))
        legacy = ext == "sis" and (
            raw[8:12] == bytes.fromhex("19040010")
            or raw.startswith(bytes.fromhex("19040010"))
        )
        check((modern or legacy) and len(raw) >= 16)
        info = "Symbian 9+" if modern else "Symbian 6–8"
    elif ext == "thm":
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as t:
            found = False
            for index, m in enumerate(t):
                path = m.name.replace("\\", "/")
                check(
                    index < 2000
                    and (m.isfile() or m.isdir())
                    and not path.startswith("/")
                    and ".." not in path.split("/")
                    and ":" not in path
                )
                found |= m.isfile() and Path(path).name.casefold() == "theme.xml"
            check(found)
        info = "Sony Ericsson"
    elif ext in ("mp4", "3gp"):
        check(raw[4:8] == b"ftyp")
        pos = raw.find(b"tkhd")
        if pos >= 4:
            end = pos + struct.unpack(">I", raw[pos - 4 : pos])[0] - 4
            if pos + 80 <= end <= len(raw):
                size = "x".join(
                    str(i >> 16) for i in struct.unpack(">II", raw[end - 8 : end])
                )
    else:
        check(
            raw.startswith(
                {
                    "mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
                    "mmf": b"MMMD",
                    "py": b"# PyS60",
                }[ext]
            )
        )
    preview = None
    if pic:
        check(pic.width * pic.height <= 6000000)
        pic.thumbnail((192, 192))
        buf = io.BytesIO()
        pic.convert("RGB").save(buf, "PNG")
        preview = buf.getvalue()
    return size, info, preview


def compatible_models(cat, ext, size):
    models = ";".join(
        m
        for m, (screen, formats) in MODELS.items()
        if ext in formats.split()
        and (
            not size
            or (cat not in (5, 6) and ext != "jar")
            or screen == size
            or (ext == "wbmp" and m == "Alcatel OT 715" and size == "96x54")
        )
        and (ext != "thm" or size or "K790" in m)
    )
    if size == "72x14" and ext == "wbmp":
        models = "Nokia 3310 (OTA);Siemens ME45 (просмотр);Alcatel OT 715 (просмотр)"
    return models


def add(db, cat, name, raw, title="", body="", root=ROOT, *, replace_id=None):
    ext = Path(name).suffix.lower()[1:]
    check(ext != "py" or name == "dice.py" and raw == Path("seed/dice.py").read_bytes())
    digest = hashlib.sha256(raw).hexdigest()
    if db.execute("select id from files where hash=?", (digest,)).fetchone():
        return "Дубликат"
    try:
        size, info, pic = inspect(raw, ext)
    except (
        BadRequest,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        SyntaxError,
        EOFError,
        struct.error,
        zipfile.BadZipFile,
        zlib.error,
        NotImplementedError,
        tarfile.TarError,
        Image.DecompressionBombError,
        RuntimeError,
    ) as exc:
        raise BadRequest("Не удалось проверить файл") from exc
    if ext == "jad":
        # Never serve an imported descriptor pointing to a third party.
        f = metadata(raw)
        jar = db.execute(
            "select * from files where ext='jar' and info=? and bytes=?",
            (info, f["midlet-jar-size"]),
        ).fetchone()
        check(jar)
        return "JAD проверен, используется локальный JAR №" + str(jar["id"])
    models = compatible_models(cat, ext, size)
    title = title or (info.split(" · ")[0] if ext == "jar" else Path(name).stem)
    check(title.strip())
    if replace_id is not None:
        check(
            db.execute(
                """update files set hash=?,bytes=?,info=?,preview=?,original_name=?,
            size=?,models=?,screen_source='',variant=? where id=? and ext=?""",
                (
                    digest,
                    len(raw),
                    info,
                    bool(pic),
                    name,
                    size,
                    models,
                    Path(name).stem[:60],
                    replace_id,
                    ext,
                ),
            ).rowcount
        )
    else:
        db.execute(
            "insert into files(cat,title,body,hash,ext,bytes,size,info,models,preview) values(?,?,?,?,?,?,?,?,?,?)",
            (
                cat,
                title[:70],
                body,
                digest,
                ext,
                len(raw),
                size,
                info,
                models,
                bool(pic),
            ),
        )
    (root / digest).write_bytes(raw)
    if pic:
        (root / (digest + ".png")).write_bytes(pic)
    return "Добавлено · " + title[:70]


def refresh_seed_brand(db):
    # Only replace unmodified bundled binaries. Keep existing ids, titles and statistics.
    for name, old in {
        "Counter.jar": "20ad117af01fa74ab59a291ab7725c353c6490a1eea1a4000aebe52e07e7f207",
        "Guess.jar": "a0bcee52bf411ab86c6578c2b2f8207b9efba3d3e7a1afef2c69114b80e0b1c4",
        "gprs-club.thm": "74535a2b920832ec0fae3e841b3c2a52d8e68781a03c9a81cbc5a2d7dbbbf8ae",
    }.items():
        if not db.execute("select 1 from files where hash=?", (old,)).fetchone():
            continue
        data = Path("seed", name).read_bytes()
        new = hashlib.sha256(data).hexdigest()
        _, info, _ = inspect(data, name.split(".")[-1])
        (ROOT / new).write_bytes(data)
        db.execute(
            "update or ignore files set hash=?,bytes=?,info=? where hash=?",
            (new, len(data), info, old),
        )
    db.execute(
        "update files set body=? where body=? and hash=?",
        (
            "Мелодия входящего сообщения.",
            "Короткий сигнал для входящего сообщения.",
            hashlib.sha256(Path("seed/bell.mp3").read_bytes()).hexdigest(),
        ),
    )
