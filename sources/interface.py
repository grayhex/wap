"""Rebuild the tiny interface assets from the project root with the portal venv."""

from io import BytesIO
from pathlib import Path

from PIL import Image
from resvg_py import svg_to_bytes

out = Path("static")


# A 16-unit grid, one dark contour and two tones per object.
def vector(body, size):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"><g stroke="#203348" stroke-width="1" stroke-linejoin="round" stroke-linecap="round">{body}</g></svg>'
    return svg_to_bytes(svg_string=svg, width=size)


def p(d, fill="none", stroke="#203348", w=1):
    return f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{w}"/>'


def r(x, y, w, h, fill, radius=1):
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"/>'
    )


def c(x, y, rad, fill):
    return f'<circle cx="{x}" cy="{y}" r="{rad}" fill="{fill}"/>'


a, b, g, y, v, t, w, d = (
    "#fb7770",
    "#65b7ff",
    "#72d9a1",
    "#ffcc57",
    "#b49aff",
    "#54d9d7",
    "#fff",
    "#203348",
)
icons = [
    p("M4 4.5H12Q14 5 15 12Q15 16 11 11H5Q1 16 1 12Q2 5 4 4.5Z", "#cddcea")
    + p("M3 8h4M5 6v4", stroke=d, w=1.5)
    + c(10, 9, 1, b)
    + c(12, 7, 1, a)
    + p("M8 4V3Q8 1 11 2"),
    r(1.5, 1.5, 5.5, 5.5, b)
    + r(9, 1.5, 5.5, 5.5, y)
    + r(1.5, 9, 5.5, 5.5, g)
    + r(9, 9, 5.5, 5.5, a),
    p("M8 1 15 4.5 8 8 1 4.5Z", y)
    + p("M1 4.5V12L8 15V8Z", g)
    + p("M8 8V15L15 12V4.5Z", b)
    + p("M5 3 11.5 6V9"),
    p("M5 11V4L14 1V10H12V5L7 6.5V11Z", v)
    + c(4, 12, 2.6, "#ef85c7")
    + c(11.5, 10, 2.5, v),
    r(1, 2, 14, 12, w)
    + r(2.5, 3.5, 11, 9, b, 0)
    + c(10.5, 6, 1.5, y)
    + p("M2.5 12V10L6 6 9 10 11 8 13.5 11V12.5H2.5Z", g),
    p("M3 8 9 2 14 7 8 13Z", a)
    + p("M5 6 9 2 14 7 10 11Z", b)
    + p("M10 11 14 7V14H3V11Z", y)
    + c(5.5, 10.5, 1, w),
    p("M9 1 8 6 15 5 5 15 7 9 1 10Z", y)
    + p("M3 1v4M1 3h4M13 11v4M11 13h4", stroke="#bd559a", w=1.4),
    r(1.5, 2.5, 13, 11, v)
    + p("M6 5 11 8 6 11Z", w)
    + p("M3 5v1m0 3v1M13 5v1m0 3v1", stroke=w),
    r(1, 2, 11, 8, b, 2)
    + p("M9 6H14V13H13V15L10 13H6V6Z", g)
    + p("M3 4H9M8 9H12M8 11H10"),
    p("M3 2H13Q15 2 15 4V10Q15 12 13 12H7L3 15V12Q1 12 1 10V4Q1 2 3 2Z", t)
    + p("M4 6H12M4 9H9", stroke=w, w=1.6),
    p("M7 6Q10 4 13 7L15 14H7Z", b)
    + c(10.5, 4.5, 3, y)
    + p("M1 14Q1 8 5 8Q9 8 10 14Z", g)
    + c(5, 6, 3, "#ffbe8e"),
    r(3.5, 1, 9, 14, "#d1def1", 2)
    + r(5, 3, 6, 5, t)
    + p("M5.5 10h1m2 0h2m-5 2h1m2 0h2"),
    c(8, 8, 7, b)
    + p("M1 8H15M3 4Q8 6 13 4M3 12Q8 10 13 12M8 1Q1 8 8 15Q15 8 8 1", stroke="#154676"),
    r(1, 1, 14, 14, "#ef873a", 3)
    + p("M4 4Q12 4 12 12M4 8Q8 8 8 12", stroke=w, w=1.8)
    + c(4.5, 11.5, 1, w),
    r(1.5, 3, 13, 10, "#b2d881")
    + p("M4 7h8M3 9h3m1 0h1m1 0h3", stroke="#294623", w=1.4),
    r(1, 3, 14, 10, y) + p("M1 4 8 9 15 4M1 12 6 8M15 12 10 8"),
    r(1, 1, 10, 10, b) + r(6, 6, 9, 9, y) + p("M3 8 5 3 7 6M4 6H6M8 8 10.5 13 13 8"),
    r(1, 1, 14, 14, w)
    + r(3, 3, 3, 3, d, 0)
    + r(10, 3, 3, 3, d, 0)
    + r(3, 10, 3, 3, d, 0)
    + p("M9 9h2v2h2m-4 2h1M8 4v3M4 8h2", stroke=d, w=1.6),
    r(2, 2, 11, 13, y)
    + p("M4 1V4M7 1V4M10 1V4M4 7H9M4 10H7")
    + p("M7 13 8 10 13 5 15 7 10 12Z", a),
    r(1, 2, 14, 12, "#eff5ff")
    + r(3, 5, 4, 4, b, 0)
    + p("M9 5H13M9 7H13M9 9H12M3 11H12"),
    p("M1 2Q5 1 8 4Q12 1 15 2V13Q11 12 8 15Q5 12 1 13Z", y)
    + p("M8 4V14M3 5 6 6M3 8 6 9M10 6 13 5M10 9 13 8"),
    c(5, 5, 4, y) + p("M4 14C0 14 0 8 5 9C6 3 13 4 13 9C16 9 16 14 12 14Z", "#c9edff"),
    p("M8 1 10 5 15 6 11 10 12 15 8 12 4 15 5 10 1 6 6 5Z", y),
    c(8, 8, 7, y) + p("M4 6 5 5 6 6M10 6 11 5 12 6M4 9Q8 16 12 9Z", w),
    r(2, 2, 11, 12, v)
    + p("M4 5H9M4 8H8", stroke=w)
    + p("M6 14 7 11 13 5 15 7 9 13Z", y),
    p("M1 5 5 7 6 6 4 2Q11 1 9 8L15 13 13 15 7 10Q1 11 1 5Z", "#d6e5f7"),
    c(6.5, 6.5, 5, b)
    + p("M10 10 15 15", stroke=d, w=2.5)
    + p("M4 6Q4 4 7 4", stroke=w, w=1.5),
    p("M1 4V2H7L9 4H15V14H1Z", y) + p("M1 6H15"),
]
sprite = Image.new("RGBA", (len(icons) * 32, 32))
for i, art in enumerate(icons, 1):
    sprite.paste(Image.open(BytesIO(vector(art, 32))), ((i - 1) * 32, 0))
    if i in (1, 2):
        for size in (32, 48):
            Image.open(BytesIO(vector(art, size))).quantize(64).save(
                out / (("game" if i == 1 else "app") + str(size) + ".png"),
                optimize=True,
            )
    image = Image.open(BytesIO(vector(art, 16))).quantize(32)
    image.save(out / f"i{i}.png", optimize=True)
    for name, n in [("reader", 21), ("rss", 14)]:
        if i == n:
            image.save(out / f"{name}.png", optimize=True)
sprite.save(out / "icons.png", optimize=True)
# WML glyphs are drawn separately, one byte per row. Set bits mean white.
for name, rows in {
    "get": "1818185a3c1881ff",
    "new": "102044fe447c2010",
    "find": "3c4242423c0c0603",
    "tools": "6090b07c1e0f0702",
    "book": "0066999999997e18",
    "news": "ff81bdb581bd81ff",
    "feed": "00f008e410ca2aca",
    "talk": "007e8181bd817e40",
    "users": "246666243c7eff00",
    "web": "3c5a99ff995a3c00",
    "sections": "0060fe82fe8282fe",
    "phone": "107e42427e5a5a7e",
    "logo": "007e4299a5bd427e",
    "sms": "00ff81c3a59981ff",
    "abc": "00304878484f020f",
    "qr": "e7a5e700e2a7e100",
    "note": "247e425a425a427e",
}.items():
    (out / (name + ".wbmp")).write_bytes(
        bytes([0, 0, 8, 8]) + bytes(b ^ 255 for b in bytes.fromhex(rows))
    )
for name, top, bottom in [
    ("club", "#d84452", "#8a1831"),
    ("green", "#489b46", "#226226"),
    ("blue", "#397ebe", "#134880"),
    ("gray", "#677583", "#394858"),
    ("dark", "#424242", "#282828"),
]:
    for filename, h in [(name, 23), ("cherry" if name == "club" else name, 40)]:
        if h == 23 and filename != "club":
            continue
        tile = Image.new("RGB", (1, h))
        from PIL.ImageColor import getrgb

        for y in range(h):
            tile.putpixel(
                (0, y),
                tuple(
                    round(a + (b - a) * y / (h - 1))
                    for a, b in zip(getrgb(top), getrgb(bottom))
                ),
            )
        tile.save(out / (filename + ".png"))

if __name__ == "__main__":
    # Run as .venv/bin/python -m sources.interface
    from branding import logos

    variants = logos(svg_to_bytes(svg_string=(out / "gprs.svg").read_text()))
    for key, name in [
        ("x", "club-logo.png"),
        ("xd", "club-night.png"),
        ("w", "wap.wbmp"),
    ]:
        (out / name).write_bytes(variants[key])
