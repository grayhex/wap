"""Small previews for theme packages already present in the content volume."""

import io
import re
import tarfile
import zipfile
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps

MIB = 1024**2
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
DESCRIPTORS = {"theme.xml", "theme_descriptor.xml"}
BACKGROUND = re.compile(
    r"preview|wallpaper|standby|desktop|background|idle", re.IGNORECASE
)


@dataclass(frozen=True)
class ThemeInfo:
    author: str = ""
    version: str = ""
    image: bytes = b""


def key(name):
    return name.replace("\\", "/").removeprefix("./").casefold()


def descriptor(data):
    try:
        root = fromstring(data)
    except (ParseError, DefusedXmlException, ValueError):
        return "", "", set()
    attrs = {name.casefold(): value for name, value in root.attrib.items()}
    author = attrs.get("author", "")
    author_parts = {}
    images = set()
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].casefold()
        values = {name.casefold(): value for name, value in element.attrib.items()}
        if tag in {"author", "author_firstname", "author_lastname"}:
            author_parts[tag] = (
                values.get("value") or values.get("name") or element.text or ""
            )
        if BACKGROUND.search(tag) or BACKGROUND.search(values.get("type", "")):
            for field in ("src", "source", "file", "filename"):
                if value := values.get(field):
                    images.add(key(value))
    author = (
        author
        or author_parts.get("author")
        or " ".join(
            author_parts.get(tag, "") for tag in ("author_firstname", "author_lastname")
        )
    )
    return author.strip()[:80], attrs.get("version", "").strip()[:40], images


def package_info(entries, read):
    author, version, referenced = "", "", set()
    for name in entries:
        if PurePosixPath(name).name in DESCRIPTORS:
            author, version, images = descriptor(read(entries[name], 65536))
            folder = PurePosixPath(name).parent
            referenced = images | {str(folder / image) for image in images}
            break
    candidates = []
    for name in entries:
        path = PurePosixPath(name)
        if path.suffix not in PICTURES:
            continue
        if name in referenced:
            candidates.append((0, name))
        elif BACKGROUND.search(path.stem):
            candidates.append((1, name))
    for _, name in sorted(candidates)[:8]:
        try:
            with Image.open(io.BytesIO(read(entries[name], MIB))) as image:
                if (
                    image.width < 64
                    or image.height < 48
                    or image.width * image.height > 2000000
                ):
                    continue
                image.thumbnail((220, 220))
                buf = io.BytesIO()
                ImageOps.exif_transpose(image).convert("RGB").save(
                    buf, "JPEG", quality=78
                )
                return ThemeInfo(author, version, buf.getvalue())
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return ThemeInfo(author, version)


@lru_cache(maxsize=32)
def load(path, ext):
    if ext not in {"nth", "thm", "sdt", "utz"}:
        return ThemeInfo()
    try:
        with path.open("rb") as source:
            if source.seek(0, 2) > 8 * MIB:
                return ThemeInfo()
            source.seek(0)
            if ext == "thm":
                with tarfile.open(fileobj=source, mode="r:") as archive:
                    entries = {}
                    for index, item in enumerate(archive):
                        if index >= 2000:
                            return ThemeInfo()
                        if item.isfile():
                            entries[key(item.name)] = item

                    def read(item, limit):
                        if not 0 < item.size <= limit:
                            return b""
                        with archive.extractfile(item) as image:
                            return image.read(limit + 1)

                    return package_info(entries, read)
            with zipfile.ZipFile(source) as archive:
                if len(archive.filelist) > 4000:
                    return ThemeInfo()
                entries = {
                    key(item.filename): item
                    for item in archive.filelist
                    if not item.is_dir()
                }

                def read(item, limit):
                    if (
                        not 0 < item.file_size <= limit
                        or item.flag_bits & 1
                        or item.compress_type
                        not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    ):
                        return b""
                    with archive.open(item) as image:
                        return image.read(limit + 1)

                return package_info(entries, read)
    except (
        OSError,
        EOFError,
        ValueError,
        tarfile.TarError,
        zipfile.BadZipFile,
        zlib.error,
        NotImplementedError,
    ):
        return ThemeInfo()
