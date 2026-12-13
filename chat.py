"""Public WAP rooms. One subscription follows a member across devices."""

import sqlite3
import time
from datetime import UTC, datetime

from flask import abort, g, request

DEFAULTS = [
    ("Общая", "Знакомимся и болтаем обо всём"),
    ("Мобильники", "Телефоны, прошивки и настройка WAP"),
    ("Java и Symbian", "Игры, программы и эмуляторы"),
    ("Музыка", "Мелодии, MIDI и полифония"),
]
DURATIONS = {15: "15 минут", 60: "1 час", 1440: "сутки", 0: "бессрочно"}


def migrate(db):
    db.execute(
        "create table chat_rooms(id integer primary key autoincrement,name text not null unique,topic text not null,closed integer not null default 0)"
    )
    db.executemany("insert into chat_rooms(name,topic) values(?,?)", DEFAULTS)
    db.execute(
        "create table chat_members(uid integer primary key references users on delete cascade,rid integer references chat_rooms, cursor integer not null, active integer not null)"
    )
    db.execute("create index present on chat_members(rid,active)")
    db.execute(
        "create table chat_mods(rid integer references chat_rooms,uid integer references users on delete cascade,primary key(rid,uid))"
    )
    db.execute(
        "create table chat_bans(rid integer references chat_rooms,uid integer references users on delete cascade,reason text,expiry integer,issuer text,primary key(rid,uid))"
    )
    for field in ("city", "realname", "interests", "status"):
        db.execute(f"alter table users add column {field} text not null default ''")
    db.execute(
        "create table avatars(uid integer primary key references users on delete cascade,photo blob,thumb blob,mono blob)"
    )
    db.execute("pragma user_version=11")


def key(rid):
    return "/chat" if rid == 1 else f"/chat/{rid}"


def query(stmt, *args):
    return g.db.execute(stmt, args)


def first(stmt, *args):
    return query(stmt, *args).fetchone()


def room(rid):
    return first("select * from chat_rooms where id=?", rid) or abort(404)


def user(uid):
    return first("select id,name from users where id=? and not blocked", uid) or abort(
        404
    )


def moderator(rid, uid):
    return bool(first("select 1 from chat_mods where rid=? and uid=?", rid, uid))


def ban(rid, uid):
    return first(
        "select * from chat_bans where rid=? and uid=? and (expiry=0 or expiry>?)",
        rid,
        uid,
        time.time(),
    )


def unread():
    g.chat = None
    g.new_chat = 0
    if not g.user:
        return
    uid = g.user["id"]
    g.chat = first(
        "select rid,name,cursor from chat_members join chat_rooms on rid=id where uid=?",
        uid,
    )
    if g.chat:
        g.new_chat = first(
            "select count(*) from posts p join users u on p.author=u.id where room=? and p.id>? and author<>? and not u.blocked",
            key(g.chat["rid"]),
            g.chat["cursor"],
            uid,
        )[0]


def manage(op, rid, uid, reason="", minutes=0):
    """Only the CMS can grant roles. Moderators cannot sanction peers."""
    room(rid)
    if not g.admin and not (g.user and moderator(rid, g.user["id"])):
        abort(403)
    if op == "unban":
        query("delete from chat_bans where rid=? and uid=?", rid, uid)
        return
    if op == "demote" and g.admin:
        query("delete from chat_mods where rid=? and uid=?", rid, uid)
        return
    user(uid)
    if op == "promote" and g.admin:
        query("delete from chat_bans where rid=? and uid=?", rid, uid)
        query("insert or ignore into chat_mods values(?,?)", rid, uid)
    elif op == "ban":
        if moderator(rid, uid) or (not g.admin and uid == g.user["id"]):
            abort(403, "Нельзя заблокировать модератора")
        if minutes not in DURATIONS or not reason.strip() or len(reason) > 60:
            abort(400)
        expiry = int(time.time()) + 60 * minutes if minutes else 0
        query(
            "insert or replace into chat_bans values(?,?,?,?,?)",
            rid,
            uid,
            reason,
            expiry,
            "Администратор" if g.admin else g.user["name"],
        )
        query("delete from chat_members where rid=? and uid=?", rid, uid)
    else:
        abort(403)


def administer(op, rid, value):
    if not g.admin:
        abort(403)
    if op == "room":
        name, topic = value("name", 24), value("topic", 64)
        try:
            if rid:
                room(rid)
                query(
                    "update chat_rooms set name=?,topic=? where id=?", name, topic, rid
                )
            else:
                query("insert into chat_rooms(name,topic) values(?,?)", name, topic)
        except sqlite3.IntegrityError:
            abort(400, "Такая комната уже есть")
    elif op == "close":
        room(rid)
        query("update chat_rooms set closed=1-closed where id=?", rid)
    else:
        manage(
            op,
            rid,
            request.form.get("uid", type=int),
            request.form.get("reason", "").strip(),
            request.form.get("minutes", 0, type=int),
        )


def admin_data():
    return {
        "rooms": query("select * from chat_rooms order by id").fetchall(),
        "mods": query(
            "select m.*,u.name from chat_mods m join users u on u.id=m.uid"
        ).fetchall(),
        "bans": query(
            "select b.*,u.name,datetime(expiry,'unixepoch') until from chat_bans b join users u on u.id=b.uid where expiry=0 or expiry>?",
            time.time(),
        ).fetchall(),
        "durations": DURATIONS,
    }


def subscribe(rid, uid):
    query(
        """insert into chat_members(uid,rid,cursor,active)
    values(?,?,(select coalesce(max(id),0) from posts where room=?),?)
    on conflict(uid) do update set rid=excluded.rid,active=excluded.active,
    cursor=case when rid=excluded.rid then cursor else excluded.cursor end""",
        uid,
        rid,
        key(rid),
        int(time.time()),
    )


def timeline(rid, uid, limit):
    # Stable ID boundaries keep pages intact while other people are posting.
    before = request.args.get("before", 0, int)
    after = request.args.get("after", 0, int)
    if not (0 <= before < 2**63 and 0 <= after < 2**63) or (before and after):
        abort(400)
    active = g.chat and g.chat["rid"] == rid
    base = """ from posts p join users u on u.id=p.author where p.room=? and not u.blocked"""
    stream = key(rid)
    resume = False
    if active and not before and not after and g.new_chat:
        # Own posts must not push older unread messages off a small phone page.
        cursor = g.chat["cursor"]
        recent = first(
            "select p.id" + base + " order by p.id desc limit 1 offset ?",
            stream,
            limit - 1,
        )
        if recent and first(
            "select 1" + base + " and p.id>? and p.id<? and p.author<>?",
            stream,
            cursor,
            recent[0],
            uid,
        ):
            resume = True
            after = cursor
    stmt = (
        """select p.*,u.name,exists(select 1 from chat_mods m where m.uid=p.author and m.rid=?) ismod,
      exists(select 1 from avatars a where a.uid=p.author) photo"""
        + base
    )
    if after or resume:
        posts = query(
            stmt + " and p.id>? order by p.id limit ?", rid, stream, after, limit
        ).fetchall()
    else:
        posts = query(
            stmt + " and p.id<? order by p.id desc limit ?",
            rid,
            stream,
            before or 2**63 - 1,
            limit,
        ).fetchall()[::-1]
    prev = following = None
    if posts:
        low, high = posts[0]["id"], posts[-1]["id"]
        if first("select 1" + base + " and p.id<?", stream, low):
            prev = low
        if first("select 1" + base + " and p.id>?", stream, high):
            following = high
    if active and request.method == "GET":
        cursor = g.chat["cursor"]
        if posts and not before and (not after or after <= cursor):
            cursor = max(cursor, posts[-1]["id"])
        query(
            "update chat_members set cursor=max(cursor,?),active=? where uid=? and rid=?",
            cursor,
            int(time.time()),
            uid,
            rid,
        )
        unread()
    return posts, prev, following


def register(app, page, url, jump, member, value, more, offset):
    @app.get("/chat/counts")
    def counts():
        member()
        return {
            "mail": g.unread,
            "new": g.new_chat,
            "name": g.chat["name"] if g.chat else "",
        }

    @app.get("/chat/rooms")
    def rooms():
        n = 4 if g.v == "w" else 24
        items = query(
            """select r.*,(select count(*) from chat_members m join users u on u.id=m.uid
            where m.rid=r.id and active>? and not blocked) n from chat_rooms r order by id limit ? offset ?""",
            time.time() - 300,
            n + 1,
            offset(),
        ).fetchall()
        rows = []
        for r in items[:n]:
            label = f"{r['name']} [{r['n']}]"
            if g.chat and r["id"] == g.chat["rid"]:
                label += f" · моя +{g.new_chat}"
            if r["closed"]:
                label += " · пауза"
            if g.v != "w":
                label += " — " + r["topic"]
            rows.append((label, url(f"/chat/{r['id']}")))
        return page(
            "Комнаты чата",
            more(rows, items, n, {}) + [("Правила", url("/chat/rules"))],
            "В скобках — кто заходил за 5 минут.",
        )

    @app.get("/chat/rules")
    def rules():
        return page(
            "Правила чата",
            [("Комнаты", url("/chat/rooms"))],
            "Пишите по теме, без спама и оскорблений. Не публикуйте личные данные. Модератор может удалить реплику или запретить писать в своей комнате. При вступлении счётчик переключится на новую комнату.",
        )

    @app.route("/chat", methods=["GET", "POST"])
    @app.route("/chat/<int:rid>", methods=["GET", "POST"])
    def discussion(rid=None):
        if rid is None:
            rid = g.chat["rid"] if g.chat else 1
        if request.method == "POST":
            query("begin immediate")
        r = room(rid)
        uid = g.user["id"] if g.user else None
        path = f"/chat/{rid}"
        active = g.chat and g.chat["rid"] == rid
        blocked = ban(rid, uid)
        if request.method == "POST":
            member()
            if blocked or r["closed"]:
                abort(403)
            msg = value("msg", 120)
            subscribe(rid, uid)
            query(
                "insert into posts(room,author,text) values(?,?,?)", key(rid), uid, msg
            )
            return jump(path)
        posts, prev, following = timeline(
            rid, uid, 1 if g.v == "w" else 6 if g.v == "x" else 15
        )
        mod = g.admin or moderator(rid, uid)
        rows = []
        if prev:
            rows.append(("Раньше", url(path, before=prev)))
        if following:
            rows.append(("Дальше", url(path, after=following)))
        rows.extend(
            [
                ("Обновить", url(path)),
                ("Комнаты", url("/chat/rooms")),
                ("Кто тут?", url(path + "/who")),
            ]
        )
        if g.v == "x":
            rows.remove(("Обновить", url(path)))
            rows.remove(("Комнаты", url("/chat/rooms")))
        if g.v == "w" and following:
            rows.remove(("Обновить", url(path)))
        form = None
        topic = r["topic"]
        if blocked:
            until = (
                datetime.fromtimestamp(blocked["expiry"], UTC).strftime(
                    "до %d.%m %H:%M UTC"
                )
                if blocked["expiry"]
                else "бессрочно"
            )
            topic = f"Бан {until} · {blocked['reason']}"
        elif r["closed"]:
            topic += " · Запись приостановлена"
        elif not uid:
            rows.append(("Войти", url("/login")))
        elif not active:
            form = ("Вступить", [], path + "/join")
        elif g.v == "w":
            rows.insert(0, ("Написать", url(path + "/write")))
        else:
            form = ("Отправить", [("msg", "Сообщение")], path)
        if active and g.v != "w":
            rows.append(("Выйти из комнаты", url(path + "/leave")))
        if mod and g.v == "w" and posts:
            rows.append(("Модерация", url(path + "/post/" + str(posts[0]["id"]))))
        return page(
            "Чат · " + r["name"],
            rows,
            topic if g.v != "w" or not active or r["closed"] else "",
            form,
            chat_posts=posts,
            chat_path=path,
            chat_mod=mod,
            live=bool(not following and not request.args.get("before")),
            back=url("/chat/rooms"),
            limit=120,
        )

    @app.route("/chat/<int:rid>/<action>", methods=["GET", "POST"])
    def room_action(rid, action):
        path = f"/chat/{rid}"
        if request.method == "POST":
            query("begin immediate")
        r = room(rid)
        back = [("В комнату", url(path))]
        if action == "who":
            n = 4 if g.v == "w" else 20
            users = query(
                """select id,name,m.uid is not null ismod,c.active>? present from users
             left join chat_members c on c.uid=id and c.rid=?
             left join chat_mods m on m.uid=id and m.rid=?
             where not blocked and (m.uid is not null or c.active>?) order by ismod desc,name limit ? offset ?""",
                time.time() - 300,
                rid,
                rid,
                time.time() - 300,
                n + 1,
                offset(),
            ).fetchall()
            rows = [
                (
                    u["name"]
                    + (" · мод." if u["ismod"] else "")
                    + (" · тут" if u["present"] else ""),
                    url(f"/user/{u['id']}"),
                )
                for u in users[:n]
            ]
            if g.chat and g.chat["rid"] == rid:
                back.append(("Выйти", url(path + "/leave")))
            if g.admin or moderator(rid, g.user["id"] if g.user else None):
                back.append(("Баны", url(path + "/bans")))
            return page(
                "Кто тут · " + r["name"],
                more(rows, users, n, {}) + back,
                r["topic"] + " · За 5 минут и модераторы",
            )
        if action == "bans":
            if not g.admin and not moderator(rid, member()):
                abort(403)
            items = query(
                "select name,uid,reason from chat_bans join users on uid=id where rid=? and (expiry=0 or expiry>?) limit 4 offset ?",
                rid,
                time.time(),
                offset(),
            ).fetchall()
            rows = [
                (
                    f"{u['name']} · {u['reason'][:32]}",
                    url(f"{path}/sanction/{u['uid']}/lift"),
                )
                for u in items[:3]
            ]
            return page("Снять бан", more(rows, items, 3, {}) + back)
        if action not in ("join", "leave", "write"):
            abort(404)
        uid = member()
        if action != "leave" and (r["closed"] or ban(rid, uid)):
            abort(403)
        if action == "write":
            return page(
                r["name"], back, form=("Отправить", [("msg", "Текст")], path), limit=120
            )
        if request.method == "POST":
            if action == "join":
                subscribe(rid, uid)
                return jump(path)
            query("delete from chat_members where uid=? and rid=?", uid, rid)
            return jump("/chat/rooms")
        return page(
            r["name"],
            back,
            form=(
                "Вступить" if action == "join" else "Выйти из комнаты",
                [],
                request.path,
            ),
        )

    @app.route("/chat/<int:rid>/post/<int:pid>", methods=["GET", "POST"])
    def moderate_post(rid, pid):
        if request.method == "POST":
            query("begin immediate")
        if not g.admin and not moderator(rid, member()):
            abort(403)
        post = first(
            "select author,text,name from posts join users on author=users.id where posts.id=? and room=?",
            pid,
            key(rid),
        ) or abort(404)
        path = f"/chat/{rid}"
        if request.method == "POST":
            query("delete from posts where id=? and room=?", pid, key(rid))
            return jump(path)
        rows = [
            ("Бан · " + label, url(f"{path}/sanction/{post['author']}/{duration}"))
            for duration, label in DURATIONS.items()
        ]
        return page(
            "Модерация · " + post["name"],
            rows + [("В комнату", url(path))],
            post["text"][:24] if g.v == "w" else post["text"],
            ("Удалить сообщение", [], request.path),
        )

    @app.route("/chat/<int:rid>/sanction/<int:uid>/<period>", methods=["GET", "POST"])
    def sanction(rid, uid, period):
        if request.method == "POST":
            query("begin immediate")
        if not g.admin and not moderator(rid, member()):
            abort(403)
        r = room(rid)
        name = user(uid)["name"]
        lift = period == "lift"
        if not lift and period not in map(str, DURATIONS):
            abort(404)
        path = f"/chat/{rid}"
        if request.method == "POST":
            if lift:
                manage("unban", rid, uid)
            else:
                manage("ban", rid, uid, value("reason", 60), int(period))
            return jump(path)
        return page(
            r["name"] + " · " + name,
            [("Отмена", url(path))],
            form=(
                "Снять бан" if lift else "Бан · " + DURATIONS[int(period)],
                [] if lift else [("reason", "Причина")],
                request.path,
            ),
            limit=60,
        )
