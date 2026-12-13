"""Server-side transformations for the authenticated CMS."""

import io
import math
import zipfile

from flask import Response, jsonify, request
from PIL import Image, ImageEnhance, ImageOps
from werkzeug.exceptions import BadRequest

import tones
from catalog import MIME, ROOT, add
from uploads import _video_slot
from workshop import encode

SIZES = (
    "72x14",
    "84x48",
    "96x54",
    "96x65",
    "96x90",
    "101x80",
    "100x120",
    "101x101",
    "128x128",
    "128x160",
    "132x176",
    "160x128",
    "176x208",
    "176x220",
    "208x208",
    "220x176",
    "240x240",
    "240x320",
    "320x240",
    "320x320",
    "352x416",
    "360x640",
    "640x360",
    "480x800",
    "800x480",
)


def number(field, default, lo, hi):
    value = request.form.get(field, default, type=float)
    if not math.isfinite(value) or not lo <= value <= hi:
        raise BadRequest("Проверьте параметры")
    return value


def source(db):
    file = request.files.get("source")
    if file and file.filename:
        raw = file.read(8 * 1024**2 + 1)
        if len(raw) > 8 * 1024**2:
            raise BadRequest("Исходник до 8 МиБ")
        return raw, file.filename.rsplit(".", 1)[-1].lower(), False
    row = db.execute(
        "select files.*,categories.restricted inherited from files join categories on categories.id=cat where files.id=?",
        (request.form.get("source_id", type=int),),
    ).fetchone()
    if not row:
        raise BadRequest("Выберите исходник")
    return (
        (ROOT / row["hash"]).read_bytes(),
        row["ext"],
        row["restricted"] or row["inherited"],
    )


def wallpapers(raw, action):
    sizes = list(dict.fromkeys(request.form.getlist("screens")))
    fmt = request.form.get("format", "jpg")
    if (
        not sizes
        or not set(sizes) <= set(SIZES)
        or fmt not in ("jpg", "png", "gif", "wbmp")
    ):
        raise BadRequest("Выберите экраны и формат")
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP", "GIF"]) as img:
            if img.width * img.height > 16000000:
                raise BadRequest("Изображение до 16 Мп")
            img.draft("RGB", (1600, 1600))
            src = ImageOps.exif_transpose(img).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise BadRequest("Не удалось прочитать изображение") from e
    center = (number("x", 50, 0, 100) / 100, number("y", 50, 0, 100) / 100)
    zoom = number("zoom", 1, 1, 5)
    palette = int(number("palette", 256, 2, 256))
    dither = (
        Image.Dither.FLOYDSTEINBERG if request.form.get("dither") else Image.Dither.NONE
    )
    for size in sizes:
        w, h = map(int, size.split("x"))
        scale = min(src.width / w, src.height / h) / zoom
        dx, dy = (
            (src.width - w * scale) * center[0],
            (src.height - h * scale) * center[1],
        )
        crop = src.resize(
            (w, h),
            Image.Resampling.LANCZOS,
            box=(
                dx,
                dy,
                min(src.width, dx + w * scale),
                min(src.height, dy + h * scale),
            ),
        )
        crop = ImageEnhance.Contrast(crop).enhance(number("contrast", 1, 0.2, 3))
        ext = "wbmp" if max(w, h) < 128 else fmt
        if ext == "wbmp":
            if max(w, h) >= 128:
                raise BadRequest("WBMP доступен для экранов до 127×127")
            crop = crop.convert("L").convert("1", dither=dither)
            yield size, ext, encode(crop, "png" if action == "preview" else "wbmp")
        else:
            if ext == "gif" or palette < 256:
                colors = crop.quantize(palette)
                crop = (
                    crop.quantize(palette=colors, dither=dither) if dither else colors
                )
            buf = io.BytesIO()
            if ext == "jpg":
                crop.convert("RGB").save(buf, "JPEG", quality=85)
            else:
                crop.save(buf, ext.upper())
            yield size, ext, buf.getvalue()


def process(db, op):
    if not _video_slot.acquire(blocking=False):
        raise BadRequest("Обработчик занят. Попробуйте ещё раз")
    try:
        return render(db, op)
    finally:
        _video_slot.release()


def render(db, op):
    raw, ext, private = source(db)
    action = request.form.get("action")
    if op == "tone":
        if action == "tracks":
            song = tones.parse(raw)
            return jsonify(
                [
                    f"{i + 1}. {t.name[:48]} · {sum(m.type == 'note_on' and m.velocity > 0 for m in t)} нот"
                    for i, t in enumerate(song.tracks)
                ]
            )
        fmt = request.form.get("format")
        data = tones.convert(
            raw,
            ext,
            fmt,
            number("start", 0, 0, 3600),
            number("duration", 12, 0.1, 30),
            number("speed", 1, 0.5, 2),
            int(number("track", -1, -1, 127)),
            int(number("poly", 4, 1, 16)),
            action == "preview",
        )
        if action == "preview":
            return Response(data, mimetype="audio/wav")
        results = [("", fmt, data)]
    else:
        items = wallpapers(raw, action)
        if action == "preview":
            _, fmt, data = next(items)
            return Response(data, mimetype=MIME["png" if fmt == "wbmp" else fmt])
        results = list(items)
    if action == "download":
        if len(results) == 1:
            size, fmt, data = results[0]
            return Response(
                data,
                mimetype=MIME[fmt],
                headers={
                    "Content-Disposition": f'attachment; filename="club{size}.{fmt}"'
                },
            )
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for size, fmt, data in results:
                z.writestr(size + "." + fmt, data)
        return Response(
            out.getvalue(),
            mimetype="application/zip",
            headers={"Content-Disposition": "attachment; filename=wallpapers.zip"},
        )
    name = " ".join(request.form.get("name", "").split())[:55]
    cat = request.form.get("cat", type=int)
    if (
        action != "save"
        or not name
        or not db.execute("select 1 from categories where id=?", (cat,)).fetchone()
    ):
        raise BadRequest("Укажите название и категорию")
    messages = []
    for size, fmt, data in results:
        title = (name + " " + size).strip()
        result = add(db, cat, title + "." + fmt, data, title=title)
        if cat == 5 and result.startswith("Добавлено"):
            db.execute("update files set genre='Обои' where id=last_insert_rowid()")
        if result.startswith("Добавлено") and (
            private or request.form.get("restricted")
        ):
            db.execute("update files set restricted=1 where id=last_insert_rowid()")
        messages.append(result)
    return jsonify(messages)
