"""Local Java ME metadata, icons and screen hints."""

import io
import re
import zipfile
import zlib

from PIL import Image

from catalog import compatible_models, metadata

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


def clean(text, n):
    return " ".join(text.split())[:n] if isinstance(text, str) else ""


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
