"""Small daily aggregates. Do not retain client addresses or request URLs."""

import hashlib
import shutil
import time
from pathlib import Path

from flask import g, request

from catalog import ROOT


def migrate(db):
    db.execute("""create table daily(day text primary key,views integer default 0,
    visitors integer default 0, downloads integer default 0, traffic integer default 0,
    html integer default 0, xhtml integer default 0, wml integer default 0)""")
    db.execute(
        "create table audience(day text,token blob,primary key(day,token)) without rowid"
    )


def record(response):
    if (
        request.method != "GET"
        or request.endpoint == "admin"
        or response.status_code not in (200, 206)
    ):
        return
    visitor = g.get("audience")
    view = int(bool(visitor))
    day = time.strftime("%Y-%m-%d", time.gmtime())
    db = g.db
    if db.execute("insert or ignore into daily(day) values(?)", (day,)).rowcount:
        db.execute("delete from audience where day < date(?,'-1 day')", (day,))
        db.execute("delete from daily where day < date(?,'-30 days')", (day,))
    unique = 0
    if visitor:
        token = hashlib.sha256((day + visitor).encode()).digest()[:16]
        unique = db.execute(
            "insert or ignore into audience values(?,?)", (day, token)
        ).rowcount
    db.execute(
        """update daily set views=views+?,visitors=visitors+?,downloads=downloads+?,
       traffic=traffic+?,html=html+?,xhtml=xhtml+?,wml=wml+? where day=?""",
        (
            view,
            unique,
            int(request.endpoint in ("download", "book_download")),
            response.content_length or 0,
            view * (g.v == "h"),
            view * (g.v == "x"),
            view * (g.v == "w"),
            day,
        ),
    )


def resources(db):
    disk = shutil.disk_usage(ROOT)
    values = {
        "free": disk.free,
        "total": disk.total,
        "db": db.execute("pragma page_count").fetchone()[0]
        * db.execute("pragma page_size").fetchone()[0],
    }
    root = Path("/sys/fs/cgroup")
    try:
        values["ram"] = int((root / "memory.current").read_text())
        limit = (root / "memory.max").read_text().strip()
        values["limit"] = None if limit == "max" else int(limit)
        cpu = dict(
            line.split() for line in (root / "cpu.stat").read_text().splitlines()
        )
        values.update(cpu=int(cpu["usage_usec"]), at=time.monotonic())
    except (OSError, ValueError, KeyError):
        pass
    return values


def report(db):
    return {
        "days": [
            dict(r) for r in db.execute("select * from daily order by day desc limit 7")
        ],
        "host": resources(db),
    }
