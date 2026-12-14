"""Generate bounded, passive raster logos for all three clients."""

import io
import re
from xml.etree import ElementTree

import resvg_py
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps
from werkzeug.exceptions import BadRequest

from workshop import encode

SHAPES = {
    "svg",
    "path",
    "rect",
    "circle",
    "ellipse",
    "polygon",
    "polyline",
    "line",
    "title",
    "desc",
    "g",
}
ATTRS = {
    "viewBox",
    "width",
    "height",
    "x",
    "y",
    "x1",
    "y1",
    "x2",
    "y2",
    "d",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "points",
    "fill",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "fill-rule",
    "opacity",
    "transform",
    "shape-rendering",
    "role",
    "aria-label",
}


def raster_svg(raw):
    # Rebuild from geometry only. No external resources, fonts, scripts or references.
    root = fromstring(raw, forbid_dtd=True)
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError
    level = [root]
    for _ in range(32):
        level = [child for node in level for child in node]
        if not level:
            break
    if level:
        raise ValueError
    for i, element in enumerate(root.iter()):
        tag = element.tag.removeprefix("{http://www.w3.org/2000/svg}")
        if (
            i > 512
            or tag not in SHAPES
            or (i and tag == "svg")
            or not ATTRS.issuperset(element.attrib)
            or any("url" in v.lower() for v in element.attrib.values())
        ):
            raise ValueError
    box = root.get("viewBox")
    if box:
        _, _, w, h = map(float, re.split(r"[ ,]+", box.strip()))
    else:
        w, h = float(root.get("width", "0")), float(root.get("height", "0"))
        root.set("viewBox", f"0 0 {w} {h}")
    if not (0 < w <= 100000 and 0 < h <= 100000):
        raise ValueError
    scale = min(640 / w, 192 / h)
    root.set("width", str(max(1, round(w * scale))))
    root.set("height", str(max(1, round(h * scale))))
    return resvg_py.svg_to_bytes(
        svg_string=ElementTree.tostring(root, encoding="unicode"),
        skip_system_fonts=True,
    )


def logos(raw):
    if not raw or len(raw) > 1024 * 1024:
        raise BadRequest("Логотип до 1 МиБ")
    try:
        if raw.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
            raw = raster_svg(raw)
        with Image.open(
            io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP", "GIF"]
        ) as image:
            if image.width * image.height > 4000000:
                raise ValueError
            src = ImageOps.exif_transpose(image).convert("RGBA")
    except (
        ValueError,
        OSError,
        OverflowError,
        RecursionError,
        ElementTree.ParseError,
        DefusedXmlException,
        Image.DecompressionBombError,
    ) as e:
        raise BadRequest(
            "Выберите изображение до 4 Мп или простой SVG из геометрических фигур и контуров"
        ) from e
    if src.height > src.width * 16 or src.width > src.height * 40:
        raise BadRequest("Слишком вытянутый логотип")
    src.thumbnail((640, 192), Image.Resampling.LANCZOS)
    result = {"h": encode(src, "png")}
    alpha = src.getchannel("A")
    night = src
    if alpha.getextrema()[0] == 0:
        # Keep the outline legible on a black display without adding a matte.
        night = src.point(
            [round(192 + x * 63 / 255) for x in range(256)] * 3 + list(range(256))
        )
    result["hd"] = encode(night, "png")
    background = Image.new("RGB", src.size, "white")
    background.paste(src, mask=src.getchannel("A"))
    if alpha.getextrema() == (0, 255) and background.convert("L").getextrema()[0] > 210:
        background = ImageOps.invert(alpha)
    tiny = ImageOps.contain(background, (88, 16), Image.Resampling.LANCZOS)
    mono = ImageOps.autocontrast(tiny.convert("L")).point(
        lambda p: 255 if p > 165 else 0, "1"
    )
    if mono.getextrema()[0] == mono.getextrema()[1]:
        raise BadRequest("Добавьте контрастные детали для монохромного экрана")
    result["w"] = encode(mono, "wbmp")
    return result


def mobile_logo(raw):
    """Fit a transparent header before an S60 browser resamples the bitmap."""
    with Image.open(io.BytesIO(raw)) as source:
        logo = source.convert("RGBA")
        bounds = logo.getchannel("A").getbbox()
        if bounds:
            logo = logo.crop(bounds)
        logo.thumbnail((312, 88), Image.Resampling.LANCZOS)
        return encode(logo, "png")
