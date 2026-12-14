"""Original miniature WAP pictograms. Run from repo root with python -m sources.catalog_icons."""

import io
from pathlib import Path

import resvg_py
from PIL import Image

from workshop import encode

# Filled silhouettes, inner highlights and details on a 16-unit grid.
icons = {
    "action": ("ff9224", "M9 1 2 9H7L6 15 14 6H9Z", "M8 4 5 8H9"),
    "adventure": (
        "32a694",
        "M8 1A7 7 0 1 1 7.99 1Z",
        "M11 4 9 9 4 12 7 6Z",
        "M11 4 7 6 9 9Z",
    ),
    "arcade": (
        "ed4d55",
        "M1 11H15V15H1ZM7 6H9V11H7ZM8 1A3 3 0 1 1 7.99 1Z",
        "M6.8 3H8M3 12.5H6",
    ),
    "board": (
        "e2a03c",
        "M1 1H15V15H1Z",
        "M2 2H6V6H2ZM10 2H14V6H10ZM6 6H10V10H6ZM2 10H6V14H2ZM10 10H14V14H10Z",
    ),
    "fighting": (
        "d94741",
        "M2 8Q1 1 8 1T14 8L11 12V15H4V12L1 10Z",
        "M4 5Q5 3 8 3M5 12H10",
        "M3 7Q8 6 6 10",
    ),
    "gambling": ("b36abe", "M2 2H14V14H2Z", "M5 4V6M11 10V12M8 7V9M5 10V12M11 4V6"),
    "logic": (
        "f1af14",
        "M6 12Q-2 3 8 1Q18 3 10 12V15H6Z",
        "M5 6Q5 4 8 3M6 12H10",
        "M7 7 8 11 9 7",
    ),
    "puzzle": (
        "66ad47",
        "M2 5H6C3 0 12 0 10 5H13V9C17 6 17 15 13 12V15H2V12C7 14 7 6 2 9Z",
        "M4 6H7L8 4",
    ),
    "quests": (
        "ecad25",
        "M1 5 4 2H9L12 5 11 9 7 10 3 8ZM10 9 12 8 15 13 13 15Z",
        "M4 5 7 4",
    ),
    "racing": (
        "ef4842",
        "M1 8 4 4H12L15 8V13H12V11H4V13H1Z",
        "M4 7 5 5H11L12 7ZM2 9H5M11 9H14",
    ),
    "rpg": ("608bdb", "M1 3 8 1 15 3 13 11 8 15 3 11Z", "M8 3V12M4 6H12"),
    "shooters": (
        "6898c9",
        "M8 1 11 8 15 11V14L8 11 1 14V11L5 8Z",
        "M8 5V9",
        "M7 13 8 15 9 13Z",
    ),
    "simulation": (
        "399bc4",
        "M1 9 7 6 7 2 8 1 9 2 9 6 15 9V11L9 10 10 14H6L7 10 1 11Z",
        "M8 4V9",
    ),
    "sport": (
        "e7edf1",
        "M8 1A7 7 0 1 1 7.99 1Z",
        "",
        "M8 5 11 7 10 10H6L5 7ZM7 1H9L8 4ZM1 6 4 7 1 9ZM15 6 12 7 15 9ZM3 13 6 11 5 14ZM13 13 10 11 11 14Z",
    ),
    "strategy": (
        "8a83bc",
        "M3 1H5V4H7V1H9V4H11V1H13V6L11 8 12 13H14V15H2V13H4L5 8 3 6Z",
        "M5 6H11M8 9V12",
    ),
    "mods": (
        "6294a4",
        "M10 1 9 5 11 7 15 5Q15 10 9 10L4 15 1 12 6 7Q5 2 10 1Z",
        "M3 12 7 8",
    ),
    "online": ("3389d7", "M8 1A7 7 0 1 1 7.99 1Z", "M2 8H14M8 2Q2 8 8 14Q14 8 8 2"),
    "adult": ("dd4267", "M8 5C3-2-3 6 8 14C19 6 13-2 8 5Z", "M4 5 5 4"),
    "homebrew": ("b28953", "M1 7 8 1 15 7H13V15H3V7Z", "M7 14V9H9V14"),
    "wallpapers": ("4895c6", "M1 2H15V14H1Z", "M2 12 6 7 9 10 11 8 14 12ZM11 4V6"),
    "photos": ("53647b", "M1 5H5L6 3H10L11 5H15V14H1Z", "M8 6A3 3 0 1 1 7.99 6ZM2 7H4"),
    "funny": (
        "f7bf28",
        "M8 1A7 7 0 1 1 7.99 1Z",
        "M5 4H6",
        "M5 6V7M11 6V7M4 9Q8 15 12 9Z",
    ),
    "nature": ("4d9e43", "M8 1 2 7H5L1 12H7V15H9V12H15L11 7H14Z", "M8 4 6 6M7 8 5 10"),
    "animals": (
        "ac825c",
        "M3 12Q8 3 13 12Q14 16 8 14Q2 16 3 12ZM2 5A1.5 2 0 1 1 1.99 5ZM6 1A1.5 2 0 1 1 5.99 1ZM11 1A1.5 2 0 1 1 10.99 1ZM14 5A1.5 2 0 1 1 13.99 5Z",
        "M6 11 8 10",
    ),
    "anime": ("c372ac", "M2 3 6 6H10L14 3V12L8 15 2 12Z", "M5 9V10M11 9V10", "M7 12H9"),
    "art": ("bd6488", "M1 14 3 9 11 1 15 5 7 13Z", "M5 10 11 4", "M2 13 4 12 3 11Z"),
    "clips": (
        "9663c5",
        "M6 2 15 1V11Q10 15 10 10L13 9V5L8 6V13Q2 17 2 12L6 11Z",
        "M7 4 14 3",
    ),
    "films": (
        "4678a1",
        "M1 2H15V14H1Z",
        "M3 3V5M3 7V9M3 11V13M13 3V5M13 7V9M13 11V13M7 5 10 8 7 11Z",
    ),
    "trailers": ("3aaa88", "M2 2H14V14H2Z", "M6 5 11 8 6 11Z"),
    "cartoons": ("d28548", "M1 1H15V12H8L4 15V12H1Z", "M4 6H5M7 6H8M10 6H11"),
    "folder": ("d79b35", "M1 3H6L8 5H15V14H1Z", "M2 7H14"),
    "other": ("738097", "M1 2H15V14H1Z", "M3 8H5M7 8H9M11 8H13"),
    "info": ("327bb1", "M8 1A7 7 0 1 1 7.99 1Z", "M8 4V5M8 7V12M6 12H10"),
    "download": ("449b53", "M6 1H10V7H14L8 13 2 7H6ZM2 15H14", "M8 3V9"),
}
icons["cars"] = icons["racing"]
icons["humor"] = icons["funny"]
# Application categories and handset families
disc = "M1 8a7 7 0 1 1 14 0A7 7 0 1 1 1 8"
phone = "M4 1h8q1 0 1 2v10q0 2-1 2H4q-1 0-1-2V3q0-2 1-2"
icons.update(
    {
        "browser": (
            "279edd",
            disc,
            "M1 8H15M3 4H13M3 12H13M8 1V15",
            "M8 1Q1 8 8 15Q4 8 8 1M8 1Q15 8 8 15Q12 8 8 1",
        ),
        "multimedia": (
            "a14fce",
            "M1 3H15V14H1Z",
            "M6 5L11 8.5 6 12Z",
            "M2.5 5v2m0 2v2m11-6v2m0 2v2",
        ),
        "pin": (
            "e54936",
            "M8 15Q-3 2 8 1Q19 2 8 15",
            "M6 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
        ),
        "reader": (
            "dc7c28",
            "M1 2L8 4 15 2V13L8 15 1 13Z",
            "M3 5L6 6M3 8L6 9M10 6L13 5M10 9L13 8",
            "M8 4V14",
        ),
        "talk": ("62af38", "M1 2H15V11H8L4 15V11H1Z", "M3 5H13M3 8H10"),
        "bluetooth": (
            "246acf",
            disc,
            "M5 5L11 11 8 13V3L11 5 5 11",
            "M8.8 5V6L10 5M8.8 10V11L10 11",
        ),
        "lock": (
            "f0b52c",
            "M2 7H4V5A4 4 0 0 1 12 5V7H14V15H2ZM6 7H10V5A2 2 0 0 0 6 5Z",
            "M3 8H13",
            "M7 10H9L8 13Z",
        ),
        "gear": (
            "7398b5",
            "M6 1H10V3L13 2 15 5 13 7V9L15 11 13 14 10 13V15H6V13L3 14 1 11 3 9V7L1 5 3 2 6 3Z",
            "M5 8a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
            "M7 8h2",
        ),
        "cloud": (
            "3ba9ef",
            "M4 13Q-2 11 3 7Q6-2 12 6Q18 7 14 13Z",
            "M8 6V12M5 9L8 6 11 9",
        ),
        "pad": (
            "8372d6",
            "M1 13L2 5Q3 2 6 4H10Q13 2 14 5L15 13Q14 15 11 11H5Q2 15 1 13",
            "M3 8H7M5 6V10",
            "M10 9h1m1-2h1",
        ),
        "s40": ("4976cc", phone, "M5 3H11V8H5ZM5 11H11M5 13H11", "M6 9H10"),
        "s60": ("40a267", phone, "M5 3H11V9H5ZM7 12H9", "M5 11v2m6-2v2"),
        "siemens": (
            "3a959d",
            "M4 1H12Q15 9 12 15H4Q1 9 4 1",
            "M5 4H11V9H5ZM6 12H10",
            "M6 2H10",
        ),
        "ericsson": (
            "73b930",
            disc,
            "M2 9Q9 11 10 2Q12 14 2 9",
            "M4 12Q12 13 13 5Q12 12 4 12",
        ),
        "uiq": ("7151ae", phone, "M5 3H11V11H5ZM7 13H9", "M9 10L14 2 15 3Z"),
        "screen": ("54c3cd", "M1 3H15V13H1Z", "M3 8V5H6M10 11H13V8", "M5 10L11 6"),
    }
)
root = Path("static/categories")
root.mkdir(exist_ok=True)
for name, (colour, shape, white, *ink) in icons.items():
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" stroke-linejoin="round">
    <linearGradient id="g" x2="0" y2="1"><stop stop-color="#fff"/><stop offset=".32" stop-color="#{colour}"/><stop offset="1" stop-color="#{colour}"/></linearGradient>
    <path d="{shape}" fill="url(#g)" stroke="#342d46"/>
    <path d="{white or "M0 0"}" fill="#fff" stroke="#fff" stroke-width="1.1"/>
    <path d="{ink[0] if ink else "M0 0"}" fill="#302d40" stroke="#302d40"/></svg>"""
    png = resvg_py.svg_to_bytes(svg_string=svg)
    (root / (name + ".png")).write_bytes(png)
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    mono = Image.new("L", image.size, 255)
    mono.paste(image.convert("L"), mask=image.getchannel("A"))
    (root / (name + ".wbmp")).write_bytes(
        encode(
            mono.resize((10, 10)).point(lambda v: 255 if v > 160 else 0, "1"), "wbmp"
        )
    )
