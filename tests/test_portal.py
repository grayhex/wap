import io
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

workspace = tempfile.TemporaryDirectory()
os.environ.update(DATA=workspace.name, ADMIN_PASSWORD="not-a-real-password", DOMAIN="")
from app import app, connect, init


def visible_text(markup):
    return re.sub(r"<[^>]+>", "", markup)


class Portal(unittest.TestCase):
    def test_chat_cms_and_ban_expiry(self):
        self.admin()
        admin = self.client
        self.client = app.test_client()
        self.register()
        self.client.get("/")
        self.assertEqual(
            self.send(
                admin, "/admin", op="chat_room", id=0, name="Тестовая", topic="Музыка"
            ).status_code,
            303,
        )
        with connect() as db:
            rid = db.execute(
                "select id from chat_rooms where name='Тестовая'"
            ).fetchone()[0]
        self.assertIn("Музыка", self.client.get(f"/chat/{rid}").text)
        self.send(admin, "/admin", op="chat_close", id=rid)
        self.assertEqual(self.post(f"/chat/{rid}", msg="нет").status_code, 403)
        self.send(admin, "/admin", op="chat_close", id=rid)
        self.send(
            admin, "/admin", op="chat_ban", id=rid, uid=1, reason="Тест", minutes=15
        )
        self.assertEqual(self.post(f"/chat/{rid}/join").status_code, 403)
        with connect() as db:
            db.execute("update chat_bans set expiry=1 where rid=?", (rid,))
        self.assertEqual(self.post(f"/chat/{rid}/join").status_code, 303)
        self.assertEqual(
            self.client.get("/chat/counts").json,
            {"name": "Тестовая", "new": 0, "mail": 0},
        )
        self.assertEqual(app.test_client().get("/chat/counts").status_code, 403)
        self.post(f"/chat/{rid}/leave")
        with connect() as db:
            db.execute("delete from chat_bans where rid=?", (rid,))
            db.execute("delete from chat_rooms where id=?", (rid,))

    def second_user(self):
        other = app.test_client()
        other.get("/register")
        with other.session_transaction() as session:
            token = session["csrf"]
        self.assertEqual(
            other.post(
                "/register", data={"csrf": token, "name": "Сосед", "pw": "abcdefgh"}
            ).status_code,
            303,
        )
        other.get("/")
        return other

    def send(self, client, path, **data):
        with client.session_transaction() as session:
            data["csrf"] = session["csrf"]
        return client.post(path, data=data)

    def test_chat_counters_and_history(self):
        self.register()
        self.client.get("/")
        other = self.second_user()
        self.assertEqual(self.post("/chat/2/join").status_code, 303)
        self.send(other, "/chat/3", msg="Другая комната")
        self.send(other, "/mail/1", msg="Секрет")
        for i in range(8):
            self.assertEqual(
                self.send(other, "/chat/2", msg=f"Реплика{i}").status_code, 303
            )
        self.post("/chat/2", msg="Мой текст")
        for path in ("/", "/account", "/chat/rooms", "/chat/3"):
            html = self.client.get(path).text
            self.assertIn("Чат +8", html)
            self.assertIn("Письма +1", html)
        self.assertIn("Сосед", self.client.get("/chat/2/who").text)
        pin = re.search("[0-9]{8}", self.post("/pin").text)[0]
        phone = app.test_client()
        token = re.search(
            r"s=([A-Za-z0-9_-]{22})", phone.post("/login?v=w", data={"pin": pin}).text
        )[1]
        wml = phone.get("/chat?v=w&s=" + token)
        ET.fromstring(wml.data)
        self.assertIn("Реплика0", wml.text)
        self.assertIn("Чат +7", wml.text)
        self.assertLess(len(wml.data), 1400)
        x = phone.get("/chat?v=x&s=" + token)
        ET.fromstring(x.data)
        self.assertLess(x.text.index("Реплика1"), x.text.index("Реплика6"))
        self.assertIn("Чат +1", x.text)
        self.assertIn("Реплика7", self.client.get("/chat").text)
        self.assertIn("Письма +1", self.client.get("/").text)
        self.assertIn("Чат +0", self.client.get("/").text)
        self.post("/chat/2/leave")
        self.assertNotIn("Чат +", self.client.get("/").text)

    def test_chat_moderation(self):
        self.register()
        self.client.get("/")
        other = self.second_user()
        admin = app.test_client()
        admin.get("/admin")
        self.send(admin, "/admin", pw="not-a-real-password")
        admin.get("/admin")
        self.assertEqual(
            self.send(admin, "/admin", op="chat_promote", id=2, uid=1).status_code, 303
        )
        self.send(other, "/chat/2", msg="Флуд")
        with connect() as db:
            pid = db.execute("select max(id) from posts").fetchone()[0]
        path = f"/chat/2/post/{pid}"
        self.assertEqual(self.send(other, path).status_code, 403)
        self.assertEqual(self.post(f"/chat/1/post/{pid}").status_code, 403)
        self.assertEqual(
            self.post("/chat/1/sanction/2/15", reason="Флуд").status_code, 403
        )
        self.assertEqual(
            self.post("/chat/2/sanction/2/15", reason="Флуд").status_code, 303
        )
        self.assertIn("Бан", other.get("/chat/2").text)
        self.assertEqual(self.send(other, "/chat/2", msg="Обход").status_code, 403)
        self.assertEqual(self.send(other, "/chat/2/join").status_code, 403)
        self.assertEqual(self.send(other, "/chat/1", msg="Разрешено").status_code, 303)
        self.assertEqual(self.post(path).status_code, 303)
        self.assertNotIn("Флуд", self.client.get("/chat/2").text)
        self.assertIn("Сосед", self.client.get("/chat/2/bans").text)
        self.assertEqual(self.post("/chat/2/sanction/2/lift").status_code, 303)
        self.assertEqual(self.send(other, "/chat/2", msg="Связь").status_code, 303)
        self.send(admin, "/admin", op="chat_demote", id=2, uid=1)
        self.assertEqual(
            self.post("/chat/2/sanction/2/15", reason="Флуд").status_code, 403
        )

    def test_profile_photos_and_fields(self):
        self.register()
        self.client.get("/")
        self.assertEqual(
            self.post(
                "/profile",
                realname="Тест",
                city="Омск",
                interests="MIDP",
                status="На связи",
                photo=(io.BytesIO(Path("seed/fog.jpg").read_bytes()), "portrait.jpg"),
            ).status_code,
            303,
        )
        guest = app.test_client()
        for version in "hxw":
            r = guest.get("/card/1?v=" + version)
            self.assertIn("Омск", r.text)
            self.assertIn("На связи", r.text)
            self.assertIn("/avatar/1/", r.text)
            if version != "h":
                ET.fromstring(r.data)
            self.assertNotIn(
                "/avatar/1/", guest.get(f"/card/1?lite=1&v={version}").text
            )
        self.assertEqual(
            guest.get("/avatar/1/small.wbmp").data[:4], bytes([0, 0, 48, 48])
        )
        self.assertIn("Тестер", guest.get("/people?q=тЕс").text)
        self.assertEqual(
            self.post("/profile", photo=(io.BytesIO(b"bad"), "bad.jpg")).status_code,
            400,
        )
        self.assertEqual(guest.get("/avatar/1/face.jpg").status_code, 200)
        self.post("/profile", clear_photo=1)
        self.assertEqual(guest.get("/avatar/1/face.jpg").status_code, 404)

    def test_brand_upload(self):
        self.admin()
        for logo in ("club-logo", "club-night"):
            with Image.open(f"static/{logo}.png") as im:
                self.assertEqual(
                    im.convert("RGBA").getchannel("A").getextrema(), (0, 255)
                )
        raw = Path("static/gprs.svg").read_bytes()

        def upload(image):
            return self.post(
                "/admin", op="brand", brand=(io.BytesIO(image), "club.svg")
            )

        self.assertEqual(upload(raw).status_code, 303)
        guest = app.test_client()
        for version in ("h", "x"):
            for theme, suffix in (("dark", "d"), ("red", "")):
                url = f"/brand/{version}{suffix}.png"
                self.assertIn(url, guest.get(f"/?v={version}&skin={theme}").text)
                response = guest.get(url)
                self.assertEqual(response.mimetype, "image/png")
                with Image.open(io.BytesIO(response.data)) as img:
                    self.assertEqual(
                        img.convert("RGBA").getchannel("A").getextrema(), (0, 255)
                    )
                    if version == "x":
                        mobile = guest.get(
                            "/?v=x&skin=" + theme, headers={"User-Agent": "NokiaE52-1"}
                        ).text
                        self.assertIn(url + "?fit=s60", mobile)
                        self.assertNotIn("max-height:54px", mobile)
                        with Image.open(
                            io.BytesIO(guest.get(url + "?fit=s60").data)
                        ) as scaled:
                            self.assertLessEqual(scaled.width, 312)
                            self.assertLessEqual(scaled.height, 88)
                            left, top, right, bottom = (
                                img.convert("RGBA").getchannel("A").getbbox()
                            )
                            self.assertAlmostEqual(
                                scaled.height,
                                scaled.width * (bottom - top) / (right - left),
                                delta=1,
                            )
                        self.assertEqual(
                            response.data, guest.get(f"/brand/h{suffix}.png").data
                        )
        self.assertIn("/brand/w.wbmp", guest.get("/?v=w").text)
        with patch.dict(os.environ, DOMAIN="gprs-club.ru"):
            wbmp = guest.get("/brand/w.wbmp")
            self.assertEqual(wbmp.mimetype, "image/vnd.wap.wbmp")
            self.assertLessEqual(len(wbmp.data), 180)
        for bad in (
            b"not an image",
            raw.replace(b"<title>", b"<script/> <title>"),
            raw.replace(b"<title>", b'<image href="https://example.com"/> <title>'),
        ):
            self.assertEqual(upload(bad).status_code, 400)
        self.assertEqual(guest.get("/brand/w.wbmp").data, wbmp.data)
        self.assertEqual(upload(Path("seed/fog.jpg").read_bytes()).status_code, 303)
        self.assertEqual(self.post("/admin", op="reset_brand").status_code, 303)
        self.assertIn("/static/gprs.svg", guest.get("/?v=h").text)
        self.assertEqual(guest.get("/brand/x.png").status_code, 404)

    def test_mobile_catalog_and_preferences(self):
        for v in ("h", "x"):
            main = self.client.get("/?v=" + v).text
            self.assertNotIn("/sites", main)
            self.assertNotIn("data-font=", main)
            self.assertNotIn("skin=auto", main)
            self.assertIn("/preferences", main)
            self.assertIn("/counter.png", main)
            card = self.client.get("/f/11?v=" + v)
            self.assertIn("MIDP-2.0", card.text)
            self.assertIn("КБ", card.text)
            self.assertNotIn("Вероятно подходит", card.text)
            self.assertIn("11.jad", card.text)
            if v == "x":
                ET.fromstring(card.data)
        self.client.get("/preferences?v=x&font=large&skin=green")
        self.assertIn("font:large", self.client.get("/?v=x").text)
        for path, icon in [
            ("/files?c=1&sort=all", "game32"),
            ("/files?c=2&all=1", "app32"),
        ]:
            page = ET.fromstring(self.client.get(path + "&v=x").data)
            images = page.findall(".//{*}img")
            self.assertTrue(
                any(icon in i.get("src") and i.get("height") == "32" for i in images)
            )
        self.assertEqual(
            Image.open(io.BytesIO(self.client.get("/counter.png").data)).size, (88, 31)
        )

    def test_operator_gallery_and_codes(self):
        import logos

        init()
        for v in "wx":
            for query in ("", "&topics=1", "&topic=1", "&id=1"):
                page = self.client.get("/tools/logo?v=" + v + query)
                self.assertEqual(page.status_code, 200)
                ET.fromstring(page.data)
        with connect() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "select count(*),count(distinct bitmap) from operators where id<=400"
                    ).fetchone()
                ),
                (400, 392),
            )
        self.assertEqual(
            self.client.get("/operator/400.otb").data,
            logos.ota(self.client.get("/operator/400.wbmp").data),
        )
        self.assertEqual(self.client.get("/logo-sms/1").status_code, 404)
        self.admin()
        self.assertEqual(
            self.post("/admin", op="operator", bits="ffff", title="Флаг").status_code,
            400,
        )
        saved = self.post("/admin", op="operator", bits="fe" * 126, title="Флаг")
        i = int(re.search(r"logo=(\d+)", saved.location)[1])
        self.assertEqual(self.client.get(f"/operator/{i}.wbmp").data[4:], b"\xfe" * 126)
        params = {
            "op": "gateway",
            "username": "user",
            "url": "http://smsbox:13013/cgi-bin/sendsms",
        }
        self.assertEqual(
            self.post("/admin", password="test-gateway-secret", **params).status_code,
            303,
        )
        self.assertNotIn("test-gateway-secret", self.client.get("/admin").text)
        self.assertEqual(self.client.get("/logo-sms/1").status_code, 404)
        self.assertEqual(
            self.post(
                "/admin", enabled="1", **(params | {"username": "other"})
            ).status_code,
            400,
        )
        self.assertEqual(self.post("/admin", enabled="1", **params).status_code, 303)
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.status = 202
            response = self.post(
                "/admin", op="sms_code", phone="+15550101234", network="25001"
            )
            code = re.search(r">([0-9a-f]{12})<", response.text)[1]
            phone = app.test_client()
            for status in (200, 400):
                result = phone.post(f"/logo-sms/{i}?v=w", data={"code": code})
                self.assertEqual(result.status_code, status)
            opener.return_value.open.assert_called_once()
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.data[:3], bytes.fromhex("52f010"))
            self.assertEqual(req.data[3:], self.client.get(f"/operator/{i}.otb").data)
            self.assertEqual(
                len(bytes.fromhex(req.get_header("X-kannel-udh"))) + len(req.data), 140
            )
        self.post("/admin", op="unlogo", id=i)
        self.post("/admin", op="gateway", clear="1")
        self.assertEqual(self.client.get("/logo-sms/1").status_code, 404)

    def test_book_manager(self):
        self.admin()
        self.post(
            "/admin",
            op="books",
            collection="Проза",
            books=[
                (io.BytesIO(b"chapter A"), "Яков - Азбука.txt"),
                (io.BytesIO(b"chapter B"), "Анна - Яблоко.txt"),
            ],
        )
        manager = self.client.get("/admin?bq=&bs=author&bc=Проза").text
        self.assertLess(manager.index("Яблоко"), manager.index("Азбука"))
        with connect() as db:
            ids = [
                row[0]
                for row in db.execute("select id from books where collection='Проза'")
            ]
        self.assertEqual(len(ids), 2)
        self.assertEqual(
            self.post(
                "/admin", op="move_books", collection="Рассказы", selected=ids
            ).status_code,
            303,
        )
        self.assertIn(
            "Рассказы [2]", visible_text(self.client.get("/books?v=x&by=folders").text)
        )
        self.assertIn("Азбука", self.client.get("/books?folder=" + str(ids[0])).text)

    def test_rss_configuration(self):
        import json

        import feeds

        self.admin()
        meta = {
            "op": "rss",
            "kind": "news",
            "name": "Новости клуба",
            "limit": "4",
            "minutes": "60",
        }
        for address in (
            "http://feed.example/rss",
            "https://127.0.0.1/",
            "https://user@site.org/",
            "https://localhost/",
        ):
            self.assertEqual(self.post("/admin", url=address, **meta).status_code, 400)
        url = "https://feed.example/rss"
        self.assertEqual(self.post("/admin", url=url, **meta).status_code, 303)
        self.assertIn("Новости клуба", self.client.get("/feeds?v=x").text)
        cfg = json.loads(feeds.CONFIG.read_text())["news"]
        self.assertEqual(cfg["minutes"], 60)
        with (
            patch(
                "socket.getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.3", 443))]
            ),
            self.assertRaises(ValueError),
        ):
            feeds.fetch_rss(url)
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(feeds, "CACHE", Path(d)),
            patch.object(
                feeds,
                "fetch_rss",
                return_value=b"<rss><channel><item><title>A</title><link>https://feed.example/a</link><description>B</description></item></channel></rss>",
            ),
        ):
            feeds.update("news", cfg)
            self.assertIn(
                "https://feed.example/a", self.client.get("/feeds/news/0").text
            )
            self.post("/admin", op="reset_rss", kind="news")
            self.assertEqual(self.client.get("/feeds/news/0").status_code, 404)

    def test_audio_previews(self):
        import tones

        self.admin()
        mid = Path("seed/bell.mid").read_bytes()
        # Decode an AMR excerpt of bell.mid even on hosts without the optional encoder.
        samples = {
            "midi": mid,
            "amr": Path("tests/bell.amr").read_bytes(),
            "mmf": Path("seed/bell.mmf").read_bytes(),
            "mp3": Path("seed/bell.mp3").read_bytes(),
            "wav": tones.convert(mid, "mid", "mp3", 0, 2, 1, -1, 4, True),
        }
        for ext, raw in samples.items():
            response = self.post(
                "/admin",
                op="tone",
                action="preview",
                format="mp3",
                source=(io.BytesIO(raw), "test." + ext),
            )
            self.assertEqual(response.data[:4], b"RIFF", ext)
            if ext == "wav":
                self.assertIn(
                    "Добавлено",
                    self.post(
                        "/admin", op="upload", id=4, files=(io.BytesIO(raw), "test.wav")
                    ).text,
                )
                with connect() as db:
                    i = db.execute("select id from files where ext='wav'").fetchone()[0]
                self.assertEqual(
                    self.post(
                        "/admin", op="tone", action="preview", format="mp3", source_id=i
                    ).mimetype,
                    "audio/wav",
                )
                self.post("/admin", op="unpublish", id=i)

    def test_mobile_navigation_and_links(self):
        init()
        for v in ("h", "x", "w"):
            home = self.client.get("/?v=" + v)
            if v != "w":
                self.assertIn("Найти игру", home.text)
                self.assertNotIn("nnproject", home.text)
            share = self.client.get("/tools/share?v=" + v)
            self.assertIn("http://wap.gprs-club.ru/", share.text)
            self.assertIn("/render/qr.", share.text)
            if v != "h":
                ET.fromstring(share.data)
                self.assertNotIn(
                    "<img", self.client.get("/tools/share?lite=1&v=" + v).text
                )
        self.assertEqual(self.client.get("/sites?group=4").status_code, 404)
        for skin in ("red", "blue", "dark", "gray", "green"):
            page = self.client.get("/?v=x&view=1&skin=" + skin)
            self.assertIn("repeat-x", page.text.split(".bar{")[1].split("}")[0])
            self.assertIn(".logo{background:transparent", page.text)

    def test_studios(self):
        import ctypes.util

        from catalog import inspect

        self.admin()
        r = self.post(
            "/admin",
            op="wall",
            source_id=12,
            screens=["96x54", "240x320", "320x240"],
            format="png",
            palette=8,
            dither=1,
            action="download",
        )
        with zipfile.ZipFile(io.BytesIO(r.data)) as z:
            self.assertEqual(z.read("96x54.wbmp")[:4], bytes([0, 0, 96, 54]))
            for size in [(240, 320), (320, 240)]:
                with Image.open(io.BytesIO(z.read(f"{size[0]}x{size[1]}.png"))) as img:
                    self.assertEqual(img.size, size)
                    self.assertLessEqual(len(img.getcolors()), 8)
        self.assertEqual(
            self.post(
                "/admin", op="wall", source_id=12, screens="5000x5000", action="save"
            ).status_code,
            400,
        )
        params = {
            "op": "tone",
            "source_id": 10,
            "track": 0,
            "speed": 1.2,
            "poly": 1,
            "duration": 2,
        }
        self.assertTrue(self.post("/admin", **params, action="tracks").json)
        self.assertTrue(
            self.post(
                "/admin", **params, action="preview", format="mid"
            ).data.startswith(b"RIFF")
        )
        for fmt in ("mid", "mp3", "mmf", "amr", "imy", "rtttl"):
            if fmt == "amr" and not ctypes.util.find_library("opencore-amrnb"):
                continue
            r = self.post("/admin", **params, action="download", format=fmt)
            self.assertEqual(r.status_code, 200, fmt)
            inspect(r.data, fmt)

    def test_section_icons(self):
        import sections

        for name in sections.LABELS.values():
            for suffix in ("png", "wbmp"):
                icon = Path("static/categories") / f"{sections.icon(name)}.{suffix}"
                self.assertTrue(icon.is_file(), icon)

    def test_translation_queue(self):
        from contextlib import closing

        import moby
        import translations

        self.admin()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(moby, "ROOT", Path(tmp)),
            closing(connect()) as db,
        ):
            moby.attach(db)
            body = "Find a key. " * 56
            self.assertTrue(
                all(len(c.encode()) <= 500 for c in translations.chunks("Тест. " * 300))
            )
            self.assertEqual(" ".join(translations.chunks(body)), body.strip())
            submitted = self.post("/admin", op="translate", body=body)
            path = "/admin?translation=" + submitted.json["id"]
            self.assertFalse(app.test_client().get(path).is_json)
            self.assertIsNone(self.client.get(path).json["result"])

            def fetch(url, limit):
                self.assertIn("langpair=en%7Cru", url)
                return '{"responseStatus":200,"responseData":{"translatedText":"Найдите ключ"}}'

            translations.process(db, fetch)
            self.assertIn("Найдите ключ", self.client.get(path).json["result"])
            self.post("/admin", op="translate", body=body)
            translations.process(
                db, lambda *_: self.fail("cached result requested twice")
            )
            job = self.post("/admin", op="translate", body="other")
            translations.process(db, lambda *_: '{"quotaFinished":true}')
            self.assertIn(
                "Лимит",
                self.client.get("/admin?translation=" + job.json["id"]).json["error"],
            )

    def test_moby_j2me_review(self):
        from contextlib import closing

        import moby

        self.admin()
        self.assertEqual(
            self.post("/admin", op="moby_key", key="private-key").status_code, 303
        )
        self.assertNotIn("private-key", self.client.get("/admin").text)
        result = {
            "game_id": 32953,
            "title": "Darkest Fear",
            "platforms": [{"platform_id": 45, "release_date": "2005-12-15"}],
            "genres": [{"name": "Adventure"}, {"name": "Arcade"}],
            "moby_score": 7.2,
            "developers": [{"company_name": "Rovio"}, {"name": "Other, Inc."}],
            "description": "<p>" + "Описание " * 120 + "Конец текста</p>",
            "screenshots": [
                {
                    "platform_id": 2,
                    "images": [{"image_url": "https://cdn.mobygames.com/wrong"}],
                },
                {
                    "platform_id": 45,
                    "images": [
                        {"image_url": "https://untrusted.example/1"},
                        {"image_url": "https://cdn.mobygames.com/shot.jpg"},
                    ],
                },
            ],
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(moby, "ROOT", Path(folder)),
            closing(connect()) as db,
        ):
            moby.attach(db)
            orig = db.execute("select body,genre from files where id=11").fetchone()
            try:
                r = self.post(
                    "/admin",
                    op="lookup",
                    jars=11,
                    fields=list(moby.FIELDS),
                    moby_id="32953",
                    overwrite=1,
                )
                self.assertEqual(r.status_code, 303)
                with (
                    patch.object(
                        moby,
                        "api",
                        side_effect=[
                            {
                                "platforms": [
                                    {"platform_name": "J2ME", "platform_id": 45}
                                ]
                            },
                            {"games": [result]},
                        ],
                    ) as api,
                    patch.object(
                        moby, "fetch", return_value=Path("seed/fog.jpg").read_bytes()
                    ) as fetch,
                ):
                    _, platform = moby.process(db, "test", None)
                    moby.process(db, "test", platform)
                    self.assertEqual(api.call_args.kwargs["platform"], 45)
                    self.assertEqual(api.call_args.kwargs["id"], "32953")
                    fetch.assert_called_once_with(
                        "https://cdn.mobygames.com/shot.jpg", 4 * 1024**2
                    )
                self.assertNotIn("MobyGames #32953", self.client.get("/f/11").text)
                self.assertIn("#32953", self.client.get("/admin").text)
                self.assertEqual(
                    self.client.get("/admin?preview=11").mimetype, "image/jpeg"
                )
                token = db.execute(
                    "select token from staging.jobs where file=11"
                ).fetchone()[0]
                text = "Перевод " + "Описание " * 80 + "Конец текста"
                self.assertEqual(
                    self.post(
                        "/admin", op="moby_text", id=11, token=token, body=text
                    ).status_code,
                    303,
                )
                self.assertNotIn("Перевод", self.client.get("/f/11").text)
                applied = self.post("/admin", op="moby_publish")
                self.assertEqual(applied.status_code, 303)
                self.assertIn(
                    "Обновлено карточек · 1", self.client.get(applied.location).text
                )
                for version in ("x", "h"):
                    card = self.client.get(f"/f/11?v={version}")
                    self.assertIn("MobyGames #32953", card.text)
                    self.assertIn("2005-12-15", card.text)
                    self.assertIn("Rovio", card.text)
                    self.assertIn("Перевод", card.text)
                    self.assertIn("tag=arcade", card.text)
                    self.assertIn("tag=adventure", card.text)
                    devs = re.findall(r"dev=([a-f0-9]{16})", card.text)
                    self.assertEqual(len(set(devs)), 2)
                    for key in [
                        "tag=arcade",
                        "tag=adventure",
                        *("dev=" + d for d in devs),
                    ]:
                        listing = self.client.get(f"/files?c=1&v={version}&{key}")
                        self.assertIn("/f/11?", listing.text)
                    self.assertNotIn(
                        "/f/11?", self.client.get("/files?c=1&dev=unknown").text
                    )
                    self.assertIn("/image/", card.text)
                    self.assertIn("Описание", card.text)
                    self.assertIn("Читать полностью", card.text)
                    self.assertNotIn("Конец текста", card.text)
                    full = self.client.get(f"/f/11?v={version}&full=1")
                    self.assertIn("Конец текста", full.text)
                    self.assertIn("Свернуть", full.text)
                    if version == "x":
                        ET.fromstring(full.data)
                wml = self.client.get("/f/11?v=w").text
                self.assertIn("tag=adventure", wml)
                self.assertIn("dev=", wml)
                self.assertIn("genre=adventure", self.client.get("/files?c=1").text)
                self.post(
                    "/admin",
                    op="lookup",
                    jars=11,
                    fields=["body"],
                    query="#32953",
                    overwrite=1,
                )
                with patch.object(moby, "api", return_value={"games": [result]}):
                    moby.process(db, "test", 45)
                self.assertEqual(
                    self.post("/admin", op="moby_publish").status_code, 303
                )
                self.assertIn("2005-12-15", self.client.get("/f/11?v=x").text)
                self.post("/admin", op="lookup", jars=11, fields=["body"])
                with patch.object(moby, "api", return_value={"games": [result]}):
                    moby.process(db, "test", 45)
                self.assertEqual(moby.summary(db, 0)["counts"], {"empty": 1})
                self.post("/admin", op="moby_clear")
                self.assertEqual(moby.summary(db, 0)["done"], 0)
            finally:
                with db:
                    db.execute("delete from game_info where file=11")
                    db.execute("delete from pictures where file=11")
                    db.execute(
                        "update files set body=?,genre=? where id=11", tuple(orig)
                    )
                self.post("/admin", op="moby_key", remove=1)

    def test_host_and_bash(self):
        import feeds

        for base, mode in [
            ("https://gprs-club.ru", "text/html"),
            ("http://wap.gprs-club.ru", "application/xhtml+xml"),
        ]:
            self.assertEqual(self.client.get("/", base_url=base).mimetype, mode)
            self.assertEqual(
                self.client.get("/?v=w", base_url=base).mimetype, "text/vnd.wap.wml"
            )
        data = feeds.parse(
            "bash",
            "<rss><channel><item><title>Цитата</title><link>https://башорг.рф/quote/1</link><description><![CDATA[А&lt;br&gt;Б]]></description></item></channel></rss>".encode(),
        )
        self.assertEqual(
            data, [("Цитата", "А Б", "https://xn--80abh7bk0c.xn--p1ai/quote/1")]
        )

    def test_library_moves_are_atomic(self):
        import directories

        endpoint = "/admin?library=1"
        self.assertFalse(self.client.get(endpoint).is_json)
        self.admin()
        self.assertEqual(
            self.client.post(
                endpoint, data={"action": "create", "source": 0, "name": "X"}
            ).status_code,
            403,
        )
        with connect() as db:
            layout = db.execute("select layout from categories where id=4").fetchone()[
                0
            ]
            root = directories.folder(db, ["MIDI"])
            film = directories.folder(db, ["MIDI", "Кино"])
            tv = directories.folder(db, ["MIDI", "Кино", "ТВ"])
            pop = directories.folder(db, ["MIDI", "Поп"])
            for i in range(55):
                db.execute(
                    "insert into files(cat,title,hash,ext,bytes,music_dir) values(4,?,?,'mid',3,?)",
                    (f"Трек {i}", f"test-move-{i}", root),
                )

        def cleanup():
            with connect() as db:
                db.execute("delete from files where hash like 'test-move-%'")
                db.execute("delete from music_dirs where section=4")
                db.execute("update categories set layout=? where id=4", (layout,))

        self.addCleanup(cleanup)
        self.assertEqual(
            self.post(endpoint, action="create", source=root, name="Жанры").status_code,
            200,
        )
        browser = self.client.get(endpoint + f"&mf={root}").json
        self.assertEqual({d["section"] for d in browser["dirs"]}, {4})
        target = next(d["id"] for d in browser["dirs"] if d["name"] == "Жанры")
        ids = [f["id"] for f in browser["files"][:2]]
        self.assertEqual((len(browser["files"]), browser["total"]), (50, 55))

        def move(src, dest, **kwargs):
            return self.post(
                endpoint, action="move", source=src, target=dest, **kwargs
            ).status_code

        self.assertEqual(move(root, tv, dirs=str([film])), 400)
        self.assertEqual(move(root, target, dirs=str([film]), files="[1]"), 400)
        self.assertEqual(move(root, target, dirs=str([film, pop]), files=str(ids)), 200)
        with connect() as db:
            self.assertEqual(
                directories.directory(db, tv)["path"], "MIDI / Жанры / Кино / ТВ"
            )
        self.assertEqual(move(target, root, dirs=str([pop]), files=str(ids[:1])), 200)
        self.assertEqual(move(root, target, all="1", q="трЕК"), 200)
        self.assertEqual(self.client.get(endpoint + f"&mf={target}").json["total"], 55)
        self.assertEqual(
            self.post(endpoint, action="create", source=root, name="Кино").status_code,
            200,
        )
        self.assertEqual(move(target, root, dirs=str([film])), 400)

        self.assertEqual(
            self.post(endpoint, action="delete", source=target).status_code, 400
        )
        self.assertEqual(
            self.post(
                endpoint, action="rename", source=film, name="Сериалы"
            ).status_code,
            200,
        )
        with connect() as db:
            self.assertEqual(
                directories.directory(db, tv)["path"], "MIDI / Жанры / Сериалы / ТВ"
            )
        self.assertEqual(
            self.post(endpoint, action="delete", source=tv).json["parent"], film
        )

    def test_track_search_votes_and_monitor(self):
        with connect() as db:
            db.execute(
                "insert into files(cat,title,original_name,hash,ext,bytes,variant,info,body) values(4,'Мелодия','Бумер_тема.mid','test-search1','mid',1,'','','')"
            )
            db.execute(
                "insert into files(cat,title,original_name,hash,ext,bytes,variant,info,body) values(1,'Игра','Darkest_Fear.jar','test-search2','jar',1,'','','')"
            )
            before = db.execute(
                "select coalesce(sum(visitors),0) from daily"
            ).fetchone()[0]

        def cleanup():
            with connect() as db:
                db.execute("delete from files where hash like 'test-search%'")

        self.addCleanup(cleanup)
        guest = app.test_client()
        for v in "hxw":

            def find(cat, q, v=v):
                return guest.get(
                    "/files",
                    query_string={"v": v, "q": q, "c": cat},
                    headers={"User-Agent": "test-analytics-device"},
                ).text

            self.assertIn("Игра", find(1, "darkest fear"))
            self.assertIn("Мелодия", find(4, "БУМЕР"))
            self.assertNotIn("Мелодия", find(1, "Бумер"))
        with connect() as db:
            self.assertEqual(
                db.execute("select sum(visitors) from daily").fetchone()[0], before + 1
            )
            fid = db.execute(
                "select id from files where cat=4 and ext='mid' and music_dir is null order by id limit 1"
            ).fetchone()[0]
        self.assertFalse(guest.get("/admin?resources=1").is_json)
        self.assertEqual(guest.post(f"/vote/{fid}", data={"score": 1}).status_code, 403)
        self.register()
        self.client.get(f"/f/{fid}?v=x")
        for score in [1, -1]:
            self.assertEqual(self.post(f"/vote/{fid}", score=score).status_code, 303)
        self.assertEqual(
            self.post(f"/comments/{fid}", msg="Тест мелодии").status_code, 303
        )
        with self.client.get(f"/d/{fid}.mid") as r:
            self.assertEqual(r.status_code, 200)
        page = self.client.get(f"/f/{fid}?v=x").data
        ET.fromstring(page)
        self.assertIn("Комментарии [1]", page.decode())
        self.assertIn("Последняя загрузка", page.decode())
        self.assertIn("Тест мелодии", self.client.get(f"/comments/{fid}").text)
        with connect() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "select count(*),sum(score) from file_votes where file=?",
                        (fid,),
                    ).fetchone()
                ),
                (1, -1),
            )
            self.assertGreater(
                db.execute("select sum(traffic) from daily").fetchone()[0], 0
            )
        self.admin()
        self.assertGreater(self.client.get("/admin?resources=1").json["total"], 0)

    def test_music_collection(self):
        import music

        self.admin()
        with self.client.session_transaction() as s:
            headers = {"X-CSRF-Token": s["csrf"], "X-Upload": "a" * 32}
        endpoint = "/admin?music=1&op="
        self.assertEqual(self.client.post(endpoint + "preview").status_code, 403)

        def send(op, data=None):
            return self.client.post(endpoint + op, headers=headers, data=data)

        def upload(entries):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
                for path, raw in entries.items():
                    z.writestr(path, raw)
            raw = data.getvalue()
            self.assertEqual(send("append&offset=0", raw[:12]).json["offset"], 12)
            self.assertEqual(send("append&offset=1", raw[12:]).status_code, 400)
            self.assertEqual(
                send("append&offset=12", raw[12:]).json["offset"], len(raw)
            )

        with connect() as db:
            layout = db.execute("select layout from categories where id=4").fetchone()[
                0
            ]

        def cleanup():
            with connect() as db:
                db.execute("delete from files where cat=4 and music_dir is not null")
                db.execute("delete from music_dirs where section=4")
                db.execute("update categories set layout=? where id=4", (layout,))

        self.addCleanup(cleanup)
        guest = app.test_client()
        mid = Path("seed/bell.mid").read_bytes() + b"collection"
        mmf = Path("seed/bell.mmf").read_bytes() + b"collection"
        with tempfile.TemporaryDirectory() as d, patch.object(music, "SPOOL", Path(d)):
            upload({"../escape.mid": mid})
            self.assertEqual(send("preview").status_code, 400)
            upload(
                {
                    "MIDI/Исполнители/A/Artist/Мотив.MIDI": mid,
                    "MMF/По алфавиту/A/Мотив.mmf": mmf,
                    "copy.mid": mid,
                    "readme.txt": b"",
                    "bad.mid": b"<html>",
                }
            )
            info = send("preview").json
            self.assertEqual((info["count"], info["ignored"]), (4, 1))
            self.assertNotIn("MIDI [1]", visible_text(guest.get("/files?c=4&v=h").text))
            result = send("publish", {"position": 0}).json
            self.assertEqual(
                result,
                {"position": 4, "added": 2, "duplicates": 1, "errors": ["bad.mid"]},
            )
            upload({"A/Artist/Снова.mid": mid, "A/Artist/Новая.mid": mid + b"2"})
            options = {"section": "Исполнители", "position": 0}
            self.assertEqual(
                send("preview", options).json["folders"], [["MIDI / Исполнители", 2]]
            )
            self.assertEqual(send("publish", options).json["added"], 1)
            upload({"MIDI/Закрытая/test.mid": mid + b"3"})
            self.assertEqual(
                send("publish", {"position": 0, "restricted": "1"}).json["added"], 1
            )
            send("discard")
            self.assertFalse(list(Path(d).iterdir()))
        with connect() as db:
            folder = db.execute(
                "select id from music_dirs where path='MIDI / Исполнители / A / Artist'"
            ).fetchone()[0]
            fid = db.execute(
                "select id from files where original_name='Мотив.MIDI'"
            ).fetchone()[0]
        for v in "hxw":
            root = guest.get("/files?c=4&v=" + v).text
            self.assertIn("MIDI [2]", visible_text(root))
            self.assertIn("MMF [1]", visible_text(root))
            listing = guest.get(f"/files?c=4&folder={folder}&v={v}").text
            self.assertIn("Мотив", listing)
            if v != "h":
                ET.fromstring(listing)
            if v != "w":
                self.assertIn(f"/d/{fid}.mid", listing)
        self.assertIn(
            "Все по фильтру (2)", self.client.get(f"/admin?fc=4&mf={folder}").text
        )
        with guest.get(f"/d/{fid}.mid") as response:
            self.assertEqual(response.data, mid)

    def test_midi_genres(self):
        self.admin()
        raw = Path("seed/bell.mid").read_bytes()
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as archive:
            archive.writestr(
                "Music/Рок/Север.MIDI", raw.replace(b"\xc0\x0a", b"\xc0\x33")
            )
            archive.writestr("Jazz/Blue.mid", raw.replace(b"\xc0\x0a", b"\xc0\x34"))
            archive.writestr("Jazz/broken.mid", b"bad")
        with connect() as db:
            prev = db.execute("select layout from categories where id=4").fetchone()[0]
        try:
            self.post(
                "/admin",
                op="upload",
                kind=4,
                id=4,
                layout="genres",
                files=(io.BytesIO(z.getvalue()), "midi.zip"),
            )
            for mode in "wxh":
                doc = self.client.get("/files?c=4&v=" + mode)
                self.assertIn("Jazz [1]", visible_text(doc.text))
                self.assertIn("Рок [1]", visible_text(doc.text))
                self.assertIn(
                    "Север", self.client.get(f"/files?c=4&v={mode}&genre=Рок").text
                )
        finally:
            with connect() as db:
                db.execute("update categories set layout=? where id=4", (prev,))
                ids = [
                    r[0]
                    for r in db.execute(
                        "select id from files where cat=4 and title in ('Север','Blue')"
                    )
                ]
            self.post("/admin", op="batch", command="unpublish", selected=ids)

    def test_wap_switch_from_html_only_pages(self):
        from html import unescape

        self.admin()
        for path in ("/admin?v=h&fc=1&fq=private", "/register?v=h"):
            with self.subTest(path=path):
                footer = self.client.get(path).text.split("<footer>")[-1]
                links = re.findall(r'href="([^"]+)">WAP&#160;', footer)
                targets = [unescape(link) for link in links]
                self.assertEqual(targets, ["/?v=x&view=1", "/?v=w"])
                for target in targets:
                    response = self.client.get(target)
                    self.assertEqual(response.status_code, 200)
                    ET.fromstring(response.data)
        for mode in ("x", "w"):
            self.assertEqual(self.client.get("/admin?v=" + mode).status_code, 403)

    def test_modes_keep_catalog_and_login(self):
        from urllib.parse import parse_qs, urlsplit

        self.register()
        root = self.client.get("/")
        self.assertEqual(root.mimetype, "application/xhtml+xml")
        self.assertIn("Кабинет", root.text)
        self.assertEqual(
            self.client.post("/chat/1?v=x", data={"msg": "X"}).status_code, 403
        )
        self.assertEqual(self.post("/chat/1?v=x", msg="WAP").status_code, 303)
        self.admin()
        self.assertEqual(self.client.get("/").mimetype, "application/xhtml+xml")
        self.assertEqual(self.client.get("/admin").mimetype, "text/html")
        path = "/files?c=1&genre=adventure&p=18&sort=all&view=1&v=x&s=bogus&csrf=no"
        doc = ET.fromstring(self.client.get(path).data)
        target = urlsplit(
            next(a.attrib["href"] for a in doc.findall(".//{*}a") if a.text == "HTML")
        )
        self.assertEqual(target.path, "/files")
        self.assertEqual(
            parse_qs(target.query),
            {
                "c": ["1"],
                "genre": ["adventure"],
                "p": ["18"],
                "sort": ["all"],
                "v": ["h"],
            },
        )
        card = self.client.get("/f/11?v=h&shot=1&from_c=1")
        self.assertIn("/f/11?shot=1&amp;from_c=1&amp;v=x&amp;view=1", card.text)

    def test_subcategories_and_order(self):
        self.admin()
        guest = app.test_client()
        self.assertIn("Картинки", guest.get("/").text)
        self.assertIn("genre=wallpapers", guest.get("/files?c=5").text)
        for cat, genre, slug in [
            (1, "Приключения", "adventure"),
            (2, "Связь", "communication"),
            (5, "Фото", "photos"),
        ]:
            with connect() as db:
                original = db.execute(
                    "select id,genre from files where cat=?", (cat,)
                ).fetchall()
            try:
                r = self.post(
                    f"/admin?fc={cat}",
                    op="batch",
                    command="classify",
                    all_filtered=1,
                    subgroup=genre,
                )
                self.assertEqual(r.status_code, 303)
                self.assertIn(f"genre={slug}", guest.get(f"/files?c={cat}").text)
                for key in [slug, genre]:
                    r = guest.get("/files", query_string={"c": cat, "genre": key})
                    self.assertIn("/f/", r.text)
                    self.assertIn(genre, r.text)
                self.assertIn(
                    genre, self.client.get(f"/admin?fc={cat}&fg={genre}").text
                )
            finally:
                with connect() as db:
                    db.executemany(
                        "update files set genre=? where id=?",
                        [(name, i) for i, name in original],
                    )
        with connect() as db:
            db.executemany(
                "insert into books(title,author,hash) values(?,?,?)",
                [("Первый", "А", "a"), ("Второй", "Я", "b")],
            )
        self.assertEqual(
            self.post(
                "/admin", op="sorting", sort_4="title", sort_books="author"
            ).status_code,
            303,
        )
        for version in ("w", "x", "h"):
            books = self.client.get("/books?v=" + version).text
            self.assertLess(books.index("Первый"), books.index("Второй"))
            music = self.client.get("/files?all=1&c=4&v=" + version).text
            self.assertLess(music.index("MP3"), music.index("SMAF"))
        self.assertEqual(
            self.post("/admin", op="sorting", sort_4="invalid").status_code, 400
        )

    def test_browser_profiles_and_phone_cards(self):
        for ua, accept, mime in [
            ("Mozilla/5.0", "text/html,application/xhtml+xml", "application/xhtml+xml"),
            (
                "SIE-S55",
                "application/vnd.wap.xhtml+xml,text/vnd.wap.wml",
                "application/vnd.wap.xhtml+xml",
            ),
            ("UP.Browser", "application/vnd.wap.wmlc,*/*", "text/vnd.wap.wml"),
            ("SonyEricssonK790i", "text/vnd.wap.wml", "application/vnd.wap.xhtml+xml"),
            ("Nokia7110/1.0", "*/*", "text/vnd.wap.wml"),
        ]:
            r = self.client.get("/", headers={"User-Agent": ua, "Accept": accept})
            self.assertEqual(r.mimetype, mime, ua)
            ET.fromstring(r.data)
        self.assertEqual(self.client.get("/?v=h").mimetype, "text/html")
        import phones

        for model in phones.NOTES:
            r = self.client.get(
                "/tools/phones", query_string={"phone": model, "v": "w"}
            )
            self.assertEqual(r.status_code, 200)
            ET.fromstring(r.data)

    def test_jar_screen_hash(self):
        import variants

        known = "beeb1aa5b8081422753e9e12aba595b95feea9f16d99261eece0d635c71ee4d1"
        ambiguous = "247d9665fbc35d9a1e88a8b08532896cdf669f6c3e07f2628ff281528685b38b"
        self.assertEqual(variants.lookup_screen(known), "132x176")
        self.assertEqual(variants.lookup_screen(known[:-1] + "2"), "")
        self.assertEqual(variants.lookup_screen(ambiguous), "")
        with connect() as db:
            try:
                db.execute("update files set size='',hash=? where id=11", (known,))
                variants.backfill_screens(db)
                self.assertEqual(
                    tuple(
                        db.execute(
                            "select size,screen_source from files where id=11"
                        ).fetchone()
                    ),
                    ("132x176", "hash"),
                )
                db.execute("update files set size='320x240' where id=11")
                variants.backfill_screens(db)
                self.assertEqual(
                    db.execute("select size from files where id=11").fetchone()[0],
                    "320x240",
                )
            finally:
                db.rollback()

    def test_jar_screen_import(self):
        import variants

        self.admin()
        data = io.BytesIO(Path("seed/Guess.jar").read_bytes())
        with zipfile.ZipFile(data, "a") as jar:
            jar.writestr("build.txt", "hash-resolution")
        with patch.object(variants, "lookup_screen", return_value="240x320"):
            r = self.post(
                "/admin",
                op="upload",
                kind=1,
                id=1,
                game="TestScreen",
                files=(io.BytesIO(data.getvalue()), "TestScreen.jar"),
            )
        self.assertIn("JARchive", r.text)
        with connect() as db:
            i = db.execute(
                "select id from files where variant='TestScreen'"
            ).fetchone()[0]
        try:
            self.assertIn("≈240x320", self.client.get(f"/f/{i}?v=x").text)
            self.assertIn(
                "TestScreen", self.client.get("/files?v=x&c=1&size=240x320").text
            )
            self.post(
                "/admin", op="edit", id=i, cat=1, title="TestScreen", size="176x220"
            )
            card = self.client.get(f"/f/{i}?v=h").text
            self.assertIn("176x220", card)
            self.assertNotIn("≈176x220", card)
        finally:
            self.post("/admin", op="unpublish", id=i)

    def test_admin_upload_links(self):
        from html import unescape

        self.admin()
        menu = (
            self.client.get("/admin")
            .text.split('id="upload">')[1]
            .split("</section>")[0]
        )
        links = re.findall(r'href="(/admin[?]upload=[^"]+)"', menu)
        self.assertEqual(len(links), 9)
        for link in links:
            with self.subTest(link=link):
                response = self.client.get(unescape(link))
                self.assertEqual(response.status_code, 200)
                panel = response.text.split('id="upload">')[1].split("</section>")[0]
                self.assertIn('type="file"', panel)
        for dest in ("", "bogus", "9" * 30):
            self.assertEqual(
                self.client.get("/admin?upload=3&dest=" + dest).status_code, 200
            )

    def test_quick_upload_and_admin_finder(self):
        self.assertFalse(self.client.get("/admin?find=counter").is_json)
        self.admin()
        with self.client.session_transaction() as session:
            token = session["csrf"]
        admin = "/admin?v=h"
        headers = {"Accept": "application/json"}
        rejected = self.client.post(admin, headers=headers, data={"op": "upload"})
        self.assertEqual(rejected.status_code, 403)
        self.assertIn("error", rejected.json)
        # Reuse known binaries so this check leaves the existing fixtures unchanged.
        for kind, name in [
            (1, "Guess.jar"),
            (2, "Counter.jar"),
            (4, "bell.mid"),
            (5, "fog.jpg"),
            (6, "gprs-club.thm"),
            (7, "radio.gif"),
            (8, "air.3gp"),
        ]:
            with self.subTest(kind=kind):
                data = {
                    "op": "upload",
                    "csrf": token,
                    "id": kind,
                    "kind": kind,
                    "files": (io.BytesIO(Path("seed", name).read_bytes()), name),
                }
                with patch(
                    "metrics.report",
                    side_effect=AssertionError("Admin rebuilt on upload"),
                ):
                    response = self.client.post(admin, headers=headers, data=data)
                self.assertEqual(response.status_code, 200)
                self.assertIn("Дубликат", response.json["results"][0])
        book = self.client.post(
            admin,
            headers=headers,
            data={
                "op": "books",
                "csrf": token,
                "books": (io.BytesIO(b"Text of book " * 60), "Findme.txt"),
            },
        )
        self.assertIn("Добавлена книга", book.json["results"][0])
        self.assertEqual(
            self.client.get("/admin?find=FINDME").json["items"][0]["kind"], "book"
        )
        self.assertEqual(self.client.get("/admin?find=f").json, {"items": []})
        with connect() as db:
            row = db.execute(
                "select id,title,cat from files where ext='jar' limit 1"
            ).fetchone()
        result = self.client.get("/admin", query_string={"find": row["title"]}).json[
            "items"
        ]
        self.assertIn(row["id"], [r["id"] for r in result if r["kind"] == "file"])
        self.assertIn(
            "Изменить",
            self.client.get(f"/admin?fc={row['cat']}&file_id={row['id']}&edit=1").text,
        )

    def test_import_metadata_screenshot_and_cleanup(self):
        import hashlib

        self.admin()
        for flow, yes, no in [
            (1, "genre", "profile"),
            (8, "profile", "autofind"),
            (9, "books", "autofind"),
        ]:
            page = (
                self.client.get(f"/admin?upload={flow}")
                .text.split('id="upload">')[1]
                .split("</section>")[0]
            )
            self.assertIn(yes, page)
            self.assertNotIn(no, page)
        data = io.BytesIO(Path("seed/Guess.jar").read_bytes())
        with zipfile.ZipFile(data, "a") as jar:
            jar.writestr("build.txt", "cms")
        raw = data.getvalue()
        digest = hashlib.sha256(raw).hexdigest()
        r = self.post(
            "/admin",
            op="upload",
            kind=2,
            id=2,
            files=(io.BytesIO(raw), "Guess_128x160.jar"),
        )
        self.assertIn("Добавлено", r.text)
        with connect() as db:
            f = db.execute("select * from files where hash=?", (digest,)).fetchone()
        i = f["id"]
        self.assertEqual((f["genre"], f["body"], f["size"]), ("Прочее", "", "128x160"))
        r = self.post(
            "/admin",
            op="edit",
            id=i,
            cat=2,
            title="Guess [SEfan.RU]",
            body="Вручную",
            pictures=(io.BytesIO(Path("seed/fog.jpg").read_bytes()), "pic.jpg"),
        )
        self.assertEqual(r.status_code, 303)
        self.post("/admin", op="enrich", jars=[i])
        for version in "hx":
            card = self.client.get(f"/f/{i}?v={version}").text
            for label in ("/image/", "Разработчик", "Вручную"):
                self.assertIn(label, card)
        action = {"op": "batch", "all_filtered": "1"}
        self.assertEqual(
            self.post("/admin", command="move", cat=1, **action).status_code, 400
        )
        for cat, params in [
            (2, {"command": "move", "cat": 1}),
            (1, {"command": "replace", "find": "sefan.ru", "replacement": ""}),
        ]:
            self.assertEqual(
                self.post(
                    f"/admin?fc={cat}&fx=jar&fq=SEfan.RU", **params, **action
                ).status_code,
                303,
            )
        with connect() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "select cat,title from files where id=?", (i,)
                    ).fetchone()
                ),
                (1, "Guess"),
            )
        self.post("/admin", op="unpublish", id=i)

    def test_hundred_jars(self):
        self.admin()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for i in range(100):
                data = io.BytesIO(Path("seed/Guess.jar").read_bytes())
                with zipfile.ZipFile(data, "a") as jar:
                    jar.writestr("build.txt", str(i))
                z.writestr(f"Тест/Игра {i}/128x160.jar", data.getvalue())
        for label in ("Добавлено ·", "Дубликат"):
            archive.seek(0)
            r = self.post(
                "/admin",
                op="upload",
                id=1,
                kind=1,
                files=(io.BytesIO(archive.getvalue()), "100.zip"),
            )
            self.assertEqual(r.text.count(label), 100)
        with connect() as db:
            ids = [
                r[0]
                for r in db.execute(
                    "select id from files where genre='Тест' and size='128x160'"
                )
            ]
        self.assertEqual(len(ids), 100)
        import moby

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(moby, "ROOT", Path(tmp)),
        ):
            query = "/admin?jc=1&jg=Тест"
            self.assertIn("128x160.jar", self.client.get(query).text)
            self.assertEqual(self.client.get(query).text.count('name="jars"'), 50)
            self.post("/admin", op="moby_key", key="test")
            r = self.post(query, op="lookup", jars=ids[:16], fields=["facts"])
            self.assertEqual(r.status_code, 303)
            self.assertIn("Новых запросов · 16", self.client.get(r.location).text)
            for n in [84, 0]:
                r = self.post(query, op="lookup", all_jars=1, fields=["facts"])
                self.assertIn(f"added={n}", r.location)
            with connect() as db:
                moby.attach(db)
                self.assertEqual(moby.summary(db, 0)["counts"], {"waiting": 100})
                self.post("/admin", op="moby_cancel")
                self.assertEqual(moby.summary(db, 0)["counts"], {})
            self.post("/admin", op="moby_key", remove=1)
        self.post("/admin", op="sorting", sort_1="new")
        listing = app.test_client().get("/files?c=1&genre=Тест").text
        self.assertIn("Игра 99", listing)
        self.assertNotIn("Игра 0 [", listing)
        changed = self.post(
            "/admin?fc=1&fx=jar&fq=Игра",
            op="batch",
            command="replace",
            all_filtered="1",
            find="игРА",
            replacement="Тест",
        )
        self.assertEqual(changed.status_code, 303)
        with connect() as db:
            self.assertEqual(
                db.execute(
                    "select count(*) from files where genre='Тест' and title like 'Тест %'"
                ).fetchone()[0],
                100,
            )
        for start in range(0, 100, 20):
            self.post(
                "/admin",
                op="batch",
                command="unpublish",
                selected=ids[start : start + 20],
            )

    def setUp(self):
        app.testing = True
        self.client = app.test_client()
        with connect() as db:
            for t in ["attempts", "posts", "tickets", "users", "books", "settings"]:
                db.execute("delete from " + t)

    def post(self, path, **data):
        with self.client.session_transaction() as s:
            data["csrf"] = s.get("csrf")
        return self.client.post(path, data=data)

    def register(self):
        self.client.get("/register")
        res = self.post("/register", name="Тестер", pw="abcdefgh")
        self.assertEqual(res.status_code, 303)
        return res.location

    def admin(self):
        self.client.get("/admin")
        self.assertEqual(self.post("/admin", pw="not-a-real-password").status_code, 303)
        self.assertIn("Перетащите", self.client.get("/admin").text)

    def test_xml_and_negotiation(self):
        for ua, v, mime in [
            ("Alcatel-OT-715/1.0", "w", "text/vnd.wap.wml"),
            (
                "Mozilla/5.0 (SymbianOS/9.3; NokiaE72-1)",
                "x",
                "application/vnd.wap.xhtml+xml",
            ),
            ("SIEMENS-ME45/21", "w", "text/vnd.wap.wml"),
            ("SonyEricssonK790i", "x", "application/vnd.wap.xhtml+xml"),
            ("Nokia6300", "x", "application/vnd.wap.xhtml+xml"),
        ]:
            self.assertEqual(
                self.client.get("/", headers={"User-Agent": ua}).mimetype, mime
            )
            self.assertEqual(
                self.client.get("/?v=h", headers={"User-Agent": ua}).mimetype,
                "text/html",
            )
            for path in [
                "/",
                "/files",
                "/f/12",
                "/files?c=5",
                "/user/999",
                "/search",
                "/login",
                "/chat",
                "/forum",
                "/tools/logo",
                "/tools/logo?id=4",
                "/journal",
                "/read/1",
                "/mono/2",
            ]:
                r = self.client.get(path + ("&" if "?" in path else "?") + "v=" + v)
                self.assertEqual(r.mimetype, mime)
                self.assertEqual(r.status_code, 404 if path == "/user/999" else 200)
                ET.fromstring(r.data)
                if v == "w":
                    self.assertLess(len(r.data), 1400)

    def test_home_and_search(self):
        init()
        self.assertIn("Каталог загрузок", self.client.get("/?v=h").text)
        r = self.client.get(
            "/files",
            query_string={
                "model": "k790",
                "size": "240х320",
                "ext": "PNG",
                "q": "ЗАКАТ",
            },
        )
        self.assertIn("Закат над озером", r.text)
        self.assertNotIn("Перезвон", r.text)
        self.assertIn("Ничего", self.client.get("/files?model=ME45&ext=jar").text)
        self.assertEqual(self.client.get("/sites?group=4").status_code, 404)

    def test_ota(self):
        jar = self.client.get("/d/11.jar")
        self.assertEqual(jar.mimetype, "application/java-archive")
        jad = self.client.get("/d/11.jad").text
        self.assertIn("MIDlet-Jar-Size: " + str(len(jar.data)), jad)
        jar.close()
        self.assertIn("MIDlet-Jar-URL: 11.jar", jad)
        self.assertEqual(self.client.get("/d/11.png").status_code, 404)
        self.assertIn("MIDP-2.0", self.client.get("/f/11").text)

    def test_community(self):
        profile = self.register()
        self.assertEqual(
            self.client.post("/chat", data={"msg": "test"}).status_code, 403
        )
        self.post("/forum", msg="Тема")
        topic = re.search("/topic/[0-9]+", self.client.get("/forum").text)[0]
        for room in [topic, profile, "/chat"]:
            self.assertEqual(self.post(room, msg="<b>& $go").status_code, 303)
            page = self.client.get(room.split("?")[0] + "?v=w")
            ET.fromstring(page.data)
            self.assertIn("&lt;b&gt;&amp; $$go", page.text)

    def test_http_and_pin(self):
        profile = self.register()
        self.client.get(profile)
        pin = re.search("[0-9]{8}", self.post("/pin").text)[0]
        phone = app.test_client()
        with patch.dict(os.environ, DOMAIN="gprs-club.test"):
            self.assertEqual(phone.post("/admin", data={}).status_code, 403)
            self.assertTrue(
                phone.get("/?v=h").location.startswith("https://gprs-club.test/")
            )
            r = phone.post("/login?v=w", data={"pin": pin})
            self.assertEqual(
                phone.post("/login?v=w", data={"pin": pin}).status_code, 403
            )
            token = re.search(r"s=([A-Za-z0-9_-]{22})", r.text)[1]
            path = "?v=w&s=" + token
            self.assertEqual(
                phone.post(
                    "/chat" + path, data={"msg": "Телефон", "csrf": token}
                ).status_code,
                303,
            )
            self.assertIn(
                "Телефон",
                self.client.get("/chat", base_url="https://gprs-club.test").text,
            )
            phone.post("/logout" + path, data={"csrf": token})
            self.assertEqual(
                phone.post(
                    "/chat" + path, data={"msg": "test", "csrf": token}
                ).status_code,
                403,
            )

    def test_admin_batch(self):
        self.admin()
        data = io.BytesIO()
        Image.new("RGB", (42, 77)).save(data, "PNG")
        data.seek(0)
        r = self.post(
            "/admin",
            op="upload",
            id="5",
            files=[
                (data, "../safe.png"),
                (io.BytesIO(b"<html>"), "x.jpg"),
                (io.BytesIO(Path("seed/dusk.png").read_bytes()), "same.png"),
                (io.BytesIO(self.client.get("/d/11.jad").data), "Guess.jad"),
            ],
        )
        for s in ["Добавлено", "Дубликат", "Отклонён", "JAD проверен"]:
            self.assertIn(s, r.text)
        with connect() as db:
            f = db.execute("select * from files where title='safe'").fetchone()
            self.assertEqual(f["size"], "42x77")
            self.assertEqual(len(f["hash"]), 64)
            r = self.client.get("/preview/" + str(f["id"]))
            self.assertEqual(r.mimetype, "image/png")
            r.close()
            self.post("/admin", op="unpublish", id=f["id"])

    def test_moderation(self):
        profile = self.register()
        self.client.get(profile)
        self.post("/chat", msg="Тест")
        self.admin()
        self.post("/admin", op="block", id="1")
        self.assertNotIn("Тест", self.client.get("/chat").text)
        self.assertEqual(self.client.get(profile).status_code, 404)
        self.assertEqual(self.client.get("/admin?v=w").status_code, 403)

    def test_profile(self):
        profile = self.register()
        self.client.get(profile)
        self.post("/profile", phone="Siemens ME45", bio="из архива")
        self.assertIn("из архива", self.client.get("/user/1?v=w").text)
        self.assertIn("selected>Siemens ME45", self.client.get("/search?v=h").text)

    def test_ota_pixels(self):
        from logos import ota

        wbmp = bytes([0, 0, 72, 14, 128]) + bytes(125)
        self.assertEqual(ota(wbmp), bytes([0, 72, 14, 1, 127]) + bytes([255]) * 125)
        with self.assertRaises(ValueError):
            ota(wbmp[1:])

    def test_zip_folders(self):
        import zipfile

        self.admin()
        archive = io.BytesIO()
        raw = Path("seed/bell.mid").read_bytes()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for i, name in enumerate(
                [
                    "disc/01 - Ёлка.midi",
                    "ёжик.MID",
                    "Anna.mid",
                    "9 жизней.mid",
                    "!звук.mid",
                ]
            ):
                z.writestr(name, raw.replace(b"\xc0\x0a", bytes([192, 30 + i])))
            z.writestr("repeat.mid", raw)
            z.writestr("info.txt", b"readme")
        archive.seek(0)
        r = self.post("/admin", op="upload", id="0", files=(archive, "tones.zip"))
        self.assertIn("Дубликат", r.text)
        self.assertIn("пропущен", r.text)
        self.assertEqual(r.text.count("Добавлено ·"), 5)
        for version in ("h", "x", "w"):
            folders = self.client.get(
                "/folders", query_string={"c": 4, "ext": "mid", "v": version}
            )
            self.assertIn("Ё [2]", visible_text(folders.text))
            self.assertIn("A [1]", visible_text(folders.text))
            self.assertIn("0-9 [1]", visible_text(folders.text))
            self.assertIn("# [1]", visible_text(folders.text))
            listing = self.client.get(
                "/files",
                query_string={"c": 4, "ext": "mid", "letter": "Ё", "v": version},
            )
            self.assertIn("Ёлка", listing.text)
            self.assertIn("ёжик", listing.text)
            self.assertNotIn("Anna", listing.text)
            if version != "h":
                ET.fromstring(listing.data)
        with connect() as db:
            i = db.execute("select id from files where title='ёжик'").fetchone()[0]
        self.post("/admin", op="edit", id=i, cat="4", title="Вечер")
        self.assertIn(
            "В [1]", visible_text(self.client.get("/folders?c=4&ext=mid").text)
        )

    def test_bad_zip(self):
        import zipfile

        self.admin()
        for bad in ["../bad.mid", "C:/bad.mid", "/absolute.mid", "a/../../bad.mid"]:
            z = io.BytesIO()
            with zipfile.ZipFile(z, "w") as archive:
                archive.writestr("safe.mid", b"MThd012345")
                archive.writestr(bad, b"MThd012345")
            z.seek(0)
            r = self.post("/admin", op="upload", id="0", files=(z, "bad.zip"))
            self.assertIn("Недопустимый", r.text)
        with connect() as db:
            self.assertIsNone(
                db.execute(
                    "select id from files where title='safe' and ext='mid'"
                ).fetchone()
            )

    def test_convert_movie(self):
        import json
        import subprocess

        self.admin()
        with tempfile.TemporaryDirectory() as work:
            source = Path(work, "original.mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:size=320x180:duration=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=duration=1",
                    "-c:v",
                    "mpeg4",
                    "-c:a",
                    "aac",
                    str(source),
                ],
                check=True,
            )
            for profile, width in [("small", 128), ("qcif", 176), ("qvga", 320)]:
                with source.open("rb") as src:
                    r = self.post(
                        "/admin",
                        op="upload",
                        id="0",
                        profile=profile,
                        files=(src, profile + ".mp4"),
                    )
                self.assertIn("Добавлено · " + profile, r.text)
                with connect() as db:
                    f = db.execute(
                        "select * from files where title=?", (profile,)
                    ).fetchone()
                self.assertEqual((f["cat"], f["ext"]), (8, "3gp"))
                r = self.client.get(f"/d/{f['id']}.3gp")
                self.assertEqual(r.mimetype, "video/3gpp")
                info = subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-of",
                        "json",
                        "-show_streams",
                        "pipe:0",
                    ],
                    input=r.data,
                )
                r.close()
                video, audio = json.loads(info)["streams"]
                self.assertEqual(video["width"], width)
                self.assertEqual(
                    video["codec_name"], "mpeg4" if profile == "qvga" else "h263"
                )
                self.assertEqual(audio["codec_name"], "aac")
                self.assertEqual(audio["channels"], 1)
        r = self.post(
            "/admin",
            op="upload",
            id="0",
            profile="qcif",
            files=(io.BytesIO(b"invalid"), "bad.mp4"),
        )
        self.assertIn("Не удалось прочитать", r.text)

    def test_tools(self):
        from workshop import sms

        for txt, n in [
            ("Я" * 70, 1),
            ("Я" * 71, 2),
            ("a" * 160, 1),
            ("^" * 81, 2),
            ("🙂" * 36, 2),
        ]:
            self.assertIn(f"{n} SMS", sms(txt))
        for mode in ("w", "x"):
            for tool in ["logo", "sms", "latin", "qr"]:
                r = self.client.post(
                    "/tools/" + tool + "?v=" + mode, data={"text": "Привет"}
                )
                self.assertEqual(r.status_code, 200)
                ET.fromstring(r.data)
                if tool == "latin":
                    self.assertIn("Privet", r.text)
                if tool == "logo":
                    self.assertIn("logo.otb", r.text)
        for ext in ["otb", "wbmp", "png"]:
            r = self.client.get("/render/logo." + ext, query_string={"text": "Тест"})
            self.assertEqual(r.status_code, 200)
            if ext == "png":
                self.assertEqual(Image.open(io.BytesIO(r.data)).size, (72, 14))
            else:
                self.assertEqual(len(r.data), 130)
        r = self.client.get("/render/qr.wbmp?text=hello&v=w")
        self.assertLessEqual(r.data[2], 96)
        self.assertEqual(r.data[2], r.data[3])

    def test_private_memo(self):
        self.register()
        self.client.get("/tools/memo")
        self.assertEqual(self.post("/tools/memo", text="Не забыть").status_code, 303)
        self.assertIn("Не забыть", self.client.get("/tools/memo").text)
        self.assertNotIn("Не забыть", app.test_client().get("/tools/memo").text)
        self.assertEqual(
            app.test_client()
            .post("/tools/memo?v=w", data={"text": "oops"})
            .status_code,
            403,
        )
        self.post("/clear-note")
        self.assertNotIn("Не забыть", self.client.get("/tools/memo").text)

    def test_phone_navigation(self):
        for v in ["x", "w"]:
            home = self.client.get("/?v=" + v)
            self.assertNotIn(b"<script", home.data)
            self.assertIn("Меню" if v == "w" else "Добро пожаловать", home.text)
            search = self.client.get("/search?v=" + v)
            fields = [
                n
                for n in ET.fromstring(search.data).iter()
                if n.tag.split("}")[-1] == "input" and n.get("type", "text") == "text"
            ]
            self.assertEqual(len(fields), 1)
            for dimension in ["ext", "size"]:
                r = self.client.get("/search?v=" + v + "&by=" + dimension)
                self.assertIn("/files?", r.text)
                ET.fromstring(r.data)
        self.assertEqual(
            self.client.get("/?v=x&view=1").mimetype, "application/xhtml+xml"
        )
        self.assertIn("view=1", self.client.get("/files?v=x&view=1").text)
        img = self.client.get("/static/wap.wbmp")
        self.assertEqual(img.mimetype, "image/vnd.wap.wbmp")
        self.assertEqual(img.data[:2], b"\0\0")
        self.assertLessEqual(img.data[2], 88)
        self.assertLessEqual(img.data[3], 16)
        self.assertEqual(len(img.data), 4 + ((img.data[2] + 7) // 8) * img.data[3])
        img.close()

    def test_graphics_brand_and_navigation(self):
        for v in ("h", "x", "w"):
            home = self.client.get("/?v=" + v)
            self.assertIn("GPRS club", home.text)
            self.assertNotIn("Сигнал", home.text)
            self.assertNotIn("MIDI по алфавиту", home.text)
            self.assertNotIn("/folders?", home.text)
            self.assertIn("/folders?", self.client.get(f"/files?c=4&v={v}").text)
            self.assertIn(
                "MIDI [", visible_text(self.client.get(f"/folders?c=4&v={v}").text)
            )
            if v == "h":
                continue
            images = ET.fromstring(home.data).findall(".//{*}img")
            self.assertGreaterEqual(len(images), 8 if v == "w" else 10)
            for image in images:
                response = self.client.get(image.attrib["src"])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.mimetype, "image/png" if v == "x" else "image/vnd.wap.wbmp"
                )
                response.close()
            lite = self.client.get(f"/?v={v}&lite=1")
            self.assertNotIn("<img", lite.text)
            self.assertIn("lite=1", lite.text)
        self.assertIn("GPRS club", self.client.get("/d/11.jad").text)
        self.assertEqual(
            self.client.get("/pic/2.wbmp").data, Path("seed/night.wbmp").read_bytes()
        )
        raw = self.client.get("/pic/12.wbmp").data
        self.assertEqual(len(raw), 4 + (raw[2] + 7) // 8 * raw[3])
        self.assertLessEqual(raw[2], 96)
        self.assertLessEqual(raw[3], 54)
        self.assertEqual(
            self.client.get(
                "/",
                headers={
                    "User-Agent": "SonyEricssonK790i",
                    "Accept": "text/vnd.wap.wml,*/*",
                },
            ).mimetype,
            "application/vnd.wap.xhtml+xml",
        )

    def test_account_guest_and_mail(self):
        self.register()
        self.client.get("/account")
        self.assertEqual(self.post("/guest", msg="Всем привет").status_code, 303)
        self.assertIn(
            "Гостевая [1]",
            "".join(ET.fromstring(self.client.get("/?v=x").data).itertext()),
        )
        self.assertIn("Всем привет", self.client.get("/guest?v=w").text)
        first = self.client
        self.client = app.test_client()
        self.client.get("/register")
        self.assertEqual(
            self.post("/register", name="Второй", pw="abcdefgh").status_code, 303
        )
        self.client.get("/user/1")
        self.assertEqual(self.post("/mail/1", msg="Приватно & $ok").status_code, 303)
        self.assertIn("Приватно", self.client.get("/mail/1").text)
        self.assertNotIn("Приватно", app.test_client().get("/user/1").text)
        self.assertEqual(app.test_client().get("/mail/1").status_code, 403)
        self.client = app.test_client()
        self.client.get("/register")
        self.post("/register", name="Третий", pw="abcdefgh")
        self.assertNotIn("Приватно", self.client.get("/mail/1").text)
        self.assertNotIn("Приватно", self.client.get("/mail/2").text)
        self.client = first
        self.assertIn("новых 1", self.client.get("/mail").text)
        self.assertIn("Приватно", self.client.get("/mail/2").text)
        self.assertIn("новых 0", self.client.get("/mail").text)
        self.assertEqual(self.post("/star/file/12").status_code, 303)
        self.assertEqual(self.post("/star/article/1").status_code, 303)
        self.assertIn("Закат над озером", self.client.get("/favorites").text)
        self.post("/star/file/12")
        self.assertNotIn("Закат над озером", self.client.get("/favorites").text)
        self.admin()
        self.assertNotIn("Приватно", self.client.get("/admin").text)
        self.post("/admin", op="block", id="1")
        self.assertIn("Гостевая [0]", re.sub("<[^>]+>", "", self.client.get("/").text))

    def test_library_on_all_devices(self):
        from books import chunks

        self.admin()
        body = "Первая строка\n" + ("Солнце вышло из-за туч. " * 250) + "Конец."
        self.assertEqual("".join(chunks(body)), body)
        raw = body.encode("cp1251")
        fb2 = """<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info><book-title>Туман</book-title><author><first-name>Иван</first-name></author><annotation><p>Короткий рассказ</p></annotation><lang>ru</lang></title-info></description><body><section><p>Тест <emphasis>книги</emphasis>.</p></section></body></FictionBook>""".encode()
        files = [
            (io.BytesIO(raw), "Заря.txt"),
            (io.BytesIO(body.encode()), "repeat.txt"),
            (io.BytesIO(fb2), "ok.fb2"),
            (io.BytesIO(b"<!DOCTYPE test><FictionBook/>"), "bad.fb2"),
        ]
        r = self.post("/admin", op="books", books=files)
        for label in ("Добавлена книга", "Дубликат", "Проверьте файл TXT"):
            self.assertIn(label, r.text)
        with connect() as db:
            i = db.execute("select id from books where title='Заря'").fetchone()[0]
        self.assertIn("Туман", self.client.get("/books?q=ИВАН").text)
        book_id = i + 1
        self.assertEqual(self.client.get(f"/books/{book_id}.fb2").data, fb2)
        card = self.client.get(f"/books/{book_id}?v=h").text
        self.assertIn("Короткий рассказ", card)
        self.assertIn("Скачать приложение с книгой", card)
        text = self.client.get(f"/books/{book_id}.txt")
        self.assertEqual(text.text, "Тест книги.")
        self.assertIn("attachment", text.headers["Content-Disposition"])
        self.assertEqual(self.client.get(f"/books/{i}.txt").text, body)
        self.assertEqual(self.client.get(f"/books/{i}.fb2").status_code, 404)
        self.post("/admin", op="book", id=i, title="Заря", author="Лев")
        admin = self.client
        self.client = app.test_client()
        self.register()
        self.client.get("/account")
        self.post(f"/star/book/{i}")
        self.assertIn(f"/books/{i}?", self.client.get("/favorites").text)
        pin = re.search("[0-9]{8}", self.post("/pin").text)[0]
        phone = app.test_client()
        token = re.search(
            r"s=([A-Za-z0-9_-]{22})", phone.post("/login?v=w", data={"pin": pin}).text
        )[1]
        for v in ("w", "x"):
            for path in (
                "/account",
                "/favorites",
                "/books",
                f"/books/{i}",
                "/mail",
                "/community",
            ):
                r = phone.get(f"{path}?v={v}&s={token}")
                self.assertEqual(r.status_code, 200)
                ET.fromstring(r.data)
            self.assertIn(f"/books/{i}?", phone.get(f"/favorites?v={v}&s={token}").text)
            self.assertIn('href="/books?', phone.get(f"/files?v={v}&s={token}").text)
        self.assertIn("/books?", self.client.get("/files?v=h").text)
        self.assertTrue(
            self.client.get(f"/book/{i}?pos=2&v=h").location.startswith(f"/books/{i}?")
        )
        self.assertTrue(
            self.client.get(f"/mark/{i}/2?v=h").location.startswith(f"/books/{i}?")
        )
        self.client = admin
        for book in (i, i + 1):
            self.post("/admin", op="unbook", id=book)
        self.assertEqual(self.client.get(f"/book/{i}").status_code, 404)
        self.assertNotIn("Заря", phone.get(f"/favorites?v=w&s={token}").text)

    def test_catalogue_batch_and_navigation(self):
        self.admin()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for i in range(300):
                z.writestr(f"Автор {i // 10:02d}/Том {i:03d}.txt", f"Строка №{i}")
            z.writestr("Ёжов Илья — Яблоки.txt", "Текст".encode("utf-16"))
            z.writestr("Ёжов Илья - Арбуз.txt", "Стихи".encode("cp1251"))
            z.writestr("копия.txt", "Строка №0")
            z.writestr("../вне.txt", "Пропустить")
            z.writestr("не книга.txt", b"\x00")
            z.writestr("архив.jar", b"test")
        archive.seek(0)
        r = self.post("/admin", op="books", books=(archive, "library.zip"))
        self.assertEqual(r.text.count("Добавлена книга"), 302)
        self.assertIn("Дубликат", r.text)
        self.assertIn("Проверьте файл", r.text)
        r = self.client.get("/admin?bq=ЁЖОВ")
        self.assertIn("Яблоки", r.text)
        self.assertNotIn("Том 299", r.text)
        self.assertIn("Том 279", self.client.get("/admin?bp=20").text)
        for v in "hwx":

            def get(query, v=v):
                response = self.client.get(f"/books?v={v}&{query}")
                self.assertEqual(response.status_code, 200)
                if v != "h":
                    ET.fromstring(response.data)
                if v == "w":
                    self.assertLess(len(response.data), 1400)
                return response.text

            self.assertIn("По авторам [31]", visible_text(get("")))
            self.assertIn("По названиям [302]", visible_text(get("")))
            self.assertIn("А [30]", visible_text(get("by=author")))
            self.assertIn("Т [300]", visible_text(get("by=title")))
            self.assertIn("Том 014", get("by=title&letter=Т&p=14"))
            r = get("by=author&letter=Ё")
            self.assertIn("Ёжов Илья [2]", visible_text(r))
            author = re.search(r"author=(\d+)", r)[1]
            r = get("author=" + author)
            self.assertLess(r.index("Арбуз"), r.index("Яблоки"))
            self.assertIn("Яблоки", get("q=ябЛО"))
        self.assertIn(
            "Ошибка ZIP",
            self.post("/admin", op="books", books=(io.BytesIO(b"123"), "bad.zip")).text,
        )

    def test_offline_midlet(self):
        self.admin()
        body = "Глава 1\n" + "Лето, снег и берёзы. " * 800 + "\nГлава 2\nКонец."
        self.post(
            "/admin",
            op="books",
            books=[
                (io.BytesIO(body.encode()), "Лев - Чтение.txt"),
                (io.BytesIO("Чужой текст".encode()), "Другое.txt"),
            ],
        )
        with connect() as db:
            i = db.execute("select id from books where title='Чтение'").fetchone()[0]
        card = f"/books/{i}"
        for v in "hwx":
            r = self.client.get(f"{card}?v={v}")
            for ext in (".jar", ".jad", ".txt"):
                self.assertIn(card + ext, r.text)
            self.assertNotIn("Читать онлайн", r.text)
            self.assertNotIn(f"/book/{i}?", r.text)
            if v != "h":
                ET.fromstring(r.data)
        with patch.dict(os.environ, DOMAIN="gprs-club.ru"):
            client = app.test_client()
            jad = client.get(card + ".jad")
            jar = client.get(card + ".jar")
        self.assertEqual(jad.mimetype, "text/vnd.sun.j2me.app-descriptor")
        self.assertEqual(jar.mimetype, "application/java-archive")
        self.assertIn(f"MIDlet-Jar-URL: {i}.jar\r\n", jad.text)
        self.assertIn(f"MIDlet-Jar-Size: {len(jar.data)}", jad.text)
        with zipfile.ZipFile(io.BytesIO(jar.data)) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("Hinduc0der", z.read("META-INF/LICENSE.txt").decode())
            self.assertIn(b"StackMap", z.read("mdreader/ReaderCanvas.class"))
            self.assertEqual(
                z.read("mdreader/MDReaderMIDlet.class")[:4], b"\xca\xfe\xba\xbe"
            )
            manifest = z.read("META-INF/MANIFEST.MF").decode().strip()
            self.assertTrue(jad.text.startswith(manifest))
            self.assertIn("Глава 2".encode("utf-16-be"), z.read("book/info"))
            lines = []
            for name in z.namelist():
                if re.fullmatch("book/[0-9]+", name):
                    data = io.BytesIO(z.read(name))
                    for _ in range(data.read(1)[0]):
                        n = int.from_bytes(data.read(2), "big")
                        lines.append(data.read(n * 2).decode("utf-16-be"))
                    self.assertEqual(data.read(), b"")
            self.assertGreater(len(lines), 32)
            self.assertEqual(lines[:3], ["Чтение", "Лев", ""])
            self.assertEqual("".join(lines[3:]), body.replace("\n", ""))
        self.post("/admin", op="book", id=i, title="Новое, имя", author="Лев")
        self.assertIn("Новое имя", client.get(card + ".jad").text)
        self.post("/admin", op="unbook", id=i)
        self.assertEqual(client.get(card + ".jar").status_code, 404)

    def test_reference_models(self):
        phone = {"User-Agent": "Alcatel One Touch 715"}
        response = self.client.get("/f/12", headers=phone)
        self.assertIn("/pic/12.wbmp?ot=715", response.text)
        pic = self.client.get("/pic/12.wbmp?ot=715")
        self.assertGreater(pic.data[3], 54)
        self.assertLessEqual(pic.data[3], 90)
        self.assertLessEqual(len(pic.data), 1400)
        self.assertIn("Alcatel OT 715", self.client.get("/tools/phones?v=w").text)
        self.assertIn("Nokia E72", self.client.get("/tools/phones?v=x").text)
        self.assertNotIn("Ничего", self.client.get("/files?model=E72&ext=jar").text)
        self.assertNotIn("Ничего", self.client.get("/files?model=715&ext=wbmp").text)

    def test_site_themes(self):
        self.admin()
        self.assertEqual(self.post("/admin", op="theme", skin="green").status_code, 303)
        c = app.test_client()
        for skin in ("green", "blue", "gray", "dark", "red"):
            path = "/books?v=h" if skin == "green" else "/books?v=h&skin=" + skin
            self.assertIn(f'<html lang="ru" class="{skin}">', c.get(path).text)
            self.assertIn(f'class="{skin}"', c.get("/?v=h").text)
        self.assertEqual(self.post("/admin", op="theme", skin="gray").status_code, 303)
        self.assertIn('class="red"', c.get("/?v=h").text)
        self.assertIn('class="gray"', c.get("/?v=h&skin=auto").text)
        self.assertIn('class="gray"', c.get("/?v=h").text)
        self.assertIn("/static/gray.png", c.get("/?v=x").text)
        x = c.get("/books?v=x&skin=blue")
        ET.fromstring(x.data)
        self.assertIn("/static/blue.png", x.text)
        self.assertIn("skin=blue&amp;by=author", x.text)
        self.assertNotIn("skin=", c.get("/?v=w").text)
        self.assertEqual(self.post("/admin", op="theme", skin="bad").status_code, 400)

    def test_cms_game_zip_and_access(self):
        self.admin()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for size in ("128x160", "240x320"):
                data = io.BytesIO(Path("seed/Guess.jar").read_bytes())
                with zipfile.ZipFile(data, "a") as jar:
                    jar.writestr("screen.txt", size)
                z.writestr(f"Аркады/Цифры/{size}.jar", data.getvalue())
            z.writestr("Аркады/Цифры/description.txt", "Угадай число")
            for i in range(2):
                z.writestr(f"Аркады/Цифры/{i}.png", Path("seed/dusk.png").read_bytes())
        archive.seek(0)
        r = self.post("/admin", op="upload", id=1, kind=1, files=(archive, "games.zip"))
        self.assertEqual(r.text.count("Добавлено ·"), 2)
        guest = app.test_client()
        with connect() as db:
            ids = [
                r[0]
                for r in db.execute(
                    "select id from files where title='Цифры' order by id"
                )
            ]
            photo = db.execute(
                "select id from pictures where file=?", (ids[0],)
            ).fetchone()[0]
        i = ids[0]
        self.assertEqual(len(ids), 2)
        self.assertIn("Игр · 2 / JAR · 3", guest.get("/files?c=1&v=x").text)
        for v in "hx":
            self.assertIn(
                "Аркады [1]", visible_text(guest.get("/files?c=1&v=" + v).text)
            )
            self.assertIn(
                "Цифры [2]",
                visible_text(guest.get("/files?c=1&genre=Аркады&v=" + v).text),
            )
            card = guest.get(f"/f/{i}?v={v}&shot=1")
            for label in ["128x160", "240x320", "Угадай число", "[2/2]", f"/d/{i}.jad"]:
                self.assertIn(label, card.text)
            if v == "x":
                ET.fromstring(card.data)
                self.assertIn("Назад", card.text)
        self.assertEqual(guest.get(f"/image/{photo}").status_code, 200)
        self.post("/admin", op="batch", command="private", selected=ids)
        for path in [
            f"/f/{i}",
            f"/d/{i}.jar",
            f"/d/{i}.jad",
            f"/image/{photo}",
            f"/preview/{i}",
            f"/pic/{i}.wbmp",
        ]:
            self.assertEqual(guest.get(path).status_code, 404)
        self.assertIn("Ничего не найдено", guest.get("/files?q=Цифры").text)
        admin = self.client
        self.client = guest
        self.register()
        self.assertEqual(guest.get(f"/f/{i}").status_code, 200)
        jad = guest.get(f"/d/{i}.jad").text
        path = re.search(r"MIDlet-Jar-URL: (.+)\r", jad)[1]
        self.assertIn("?grant=", path)
        anon = app.test_client()
        jar = anon.get("/d/" + path)
        self.assertEqual(jar.status_code, 200)
        jar.close()
        self.assertEqual(
            anon.get(
                "/d/" + path.replace(str(i) + ".jar", str(ids[1]) + ".jar")
            ).status_code,
            404,
        )
        self.client = admin
        self.post("/admin", op="batch", command="move", selected=ids, cat=2)
        self.assertIn("Цифры", guest.get("/files?c=2&all=1").text)
        self.post("/admin", op="batch", command="unpublish", selected=ids)
        self.assertEqual(guest.get(f"/image/{photo}").status_code, 404)

    def test_cms_home_and_menu(self):
        self.admin()
        self.post("/admin", op="menu", name="Обновления")
        with connect() as db:
            section = db.execute("select max(id) from menu").fetchone()[0]
        self.post(
            "/admin",
            op="article",
            tag="Клуб",
            title="Важное объявление",
            body="Привет!\r\nОбновление",
            section=section,
            pinned=1,
            pictures=(io.BytesIO(Path("seed/dusk.png").read_bytes()), "cover.png"),
        )
        guest = app.test_client()
        with connect() as db:
            i = db.execute("select id from articles where pinned").fetchone()[0]
        for v in "hx":
            home = guest.get("/?v=" + v)
            self.assertIn("Важное объявление", home.text)
            self.assertIn("Обновления [1]", home.text)
            self.assertIn("Онлайн", home.text)
            self.assertNotIn("/admin", home.text)
            pic = re.search("/image/[0-9]+", home.text)[0]
            self.assertEqual(guest.get(pic).status_code, 200)
            if v == "x":
                ET.fromstring(home.data)
        self.post("/admin", op="menu", id=section, name="Обновления", restricted=1)
        self.assertNotIn("Важное объявление", guest.get("/").text)
        for url in (f"/section/{section}", f"/read/{i}", pic):
            self.assertEqual(guest.get(url).status_code, 404)
        self.post("/admin", op="discard", id=i)
        self.post("/admin", op="dropmenu", id=section)

    def test_cms_wap_navigation(self):
        home = self.client.get("/?v=x")
        for name in [
            "Java-игры",
            "Мелодии",
            "Сервисы",
            "Библиотека",
            "Ленты",
            "Общение",
            "Логотипы оператора",
        ]:
            self.assertIn(name, home.text)
        files = ET.fromstring(self.client.get("/files?c=5&v=x&ext=png").data)
        file = next(
            a.attrib["href"]
            for a in files.findall(".//{*}a")
            if a.attrib["href"].startswith("/f/")
        )
        card = ET.fromstring(self.client.get(file).data)
        back = next(
            a.attrib["href"]
            for a in card.findall(".//{*}a")
            if "Назад" in (a.text or "")
        )
        self.assertIn("ext=png", back)
        self.assertIn("c=5", back)

    def test_cms_alpha_and_weather(self):
        import feeds

        self.admin()
        self.post("/admin", op="category", name="Приколы", layout="alpha", restricted=1)
        with connect() as db:
            i = db.execute("select id from categories where name='Приколы'").fetchone()[
                0
            ]
        self.assertEqual(app.test_client().get(f"/files?c={i}").status_code, 404)
        self.assertIn("/folders", self.client.get(f"/files?c={i}&v=h").location)
        self.post("/admin", op="drop", id=i)
        self.post("/admin", op="city", city="Владивосток")
        doc = {
            "items": [["Владивосток", "00:00 · +8 °C, ясно, ветер 2 м/с", ""]],
            "failed": False,
        }
        with patch.object(
            feeds,
            "cached",
            side_effect=lambda k, config=None: doc if k == "weather" else {"items": []},
        ):
            self.assertIn("Владивосток +8 °C, ясно", self.client.get("/?v=x").text)

    def test_feeds_offline_and_moderation(self):
        import feeds

        raw = b"<rss><channel><item><title>A &amp; B</title><link>https://www.ixbt.com/news/test</link><description><![CDATA[<em>Hello</em> $text]]></description></item><item><title>bad</title><link>https://www.ixbt.com.example/</link></item></channel></rss>"
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(feeds, "CACHE", Path(temp)),
        ):
            with patch.object(feeds, "fetch", return_value=raw):
                feeds.update("news")
            self.assertEqual(len(feeds.cached("news")["items"]), 1)
            with (
                self.assertLogs("feeds", level="WARNING"),
                patch.object(feeds, "fetch", side_effect=TimeoutError()),
            ):
                feeds.update("news")
            self.assertTrue(feeds.cached("news")["failed"])
            self.assertIn("Hello $$text", self.client.get("/feeds/news/0?v=w").text)
            self.assertIn("архив", self.client.get("/feeds/news").text)
            self.assertIn("Новости [1]", self.client.get("/feeds?v=x").text)
            self.assertEqual(self.client.get("/feeds/unknown").status_code, 404)
            self.admin()
            self.post("/admin", op="toggle", kind="news")
            self.assertEqual(self.client.get("/feeds/news/0").status_code, 404)
            self.post("/admin", op="toggle", kind="news")
            self.assertIn("A &amp; B", self.client.get("/feeds/news").text)

    @staticmethod
    def package_bytes(entries):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for name, raw in entries.items():
                archive.writestr(name, raw)
        return buf.getvalue()

    def test_z_release_replaces_only_binary(self):
        self.admin()

        def jar(version):
            with zipfile.ZipFile("seed/Counter.jar") as archive:
                return self.package_bytes(
                    {
                        k: archive.read(k).replace(b"1.0.0", version)
                        if k.endswith(".MF")
                        else archive.read(k)
                        for k in archive.namelist()
                    }
                )

        self.post(
            "/admin",
            op="upload",
            kind=2,
            id=2,
            preserve=1,
            files=(io.BytesIO(jar(b"2.4.0")), "BlueWAP bluewap_client.jar"),
        )
        with connect() as db:
            row = db.execute(
                "select * from files where original_name='BlueWAP bluewap_client.jar'"
            ).fetchone()
            i = row["id"]
            self.assertTrue(row["music_dir"])
            db.execute(
                "update files set title='Моя утилита',body='Обзор',downloads=44 where id=?",
                (i,),
            )

        def replace(raw):
            return self.post(
                "/admin",
                op="release",
                id=i,
                expected=row["hash"],
                release=(io.BytesIO(raw), "update.jar"),
            )

        for raw in [b"bad", Path("seed/Counter.jar").read_bytes()]:
            self.assertEqual(replace(raw).status_code, 400)
        self.assertIn("2.4.0", self.client.get(f"/d/{i}.jad").text)
        new = jar(b"2.5.0")
        result = replace(new)
        self.assertEqual(result.status_code, 303)
        self.assertIn("Версия обновлена", self.client.get(result.location).text)
        self.assertEqual(replace(jar(b"2.6.0")).status_code, 400)
        with connect() as db:
            record = db.execute(
                "select title,body,downloads,music_dir from files where id=?", (i,)
            ).fetchone()
            self.assertEqual(
                tuple(record), ("Моя утилита", "Обзор", 44, row["music_dir"])
            )
        self.assertIn("2.5.0", self.client.get(f"/d/{i}.jad").text)
        with self.client.get(f"/d/{i}.jar") as response:
            self.assertEqual(response.data, new)
        self.assertFalse((Path(workspace.name) / row["hash"]).exists())

    def test_z_section_trees(self):
        import collections_map as labels

        self.admin()
        for cat, n in [(2, 6), (3, 9), (6, 17)]:
            data = self.client.get(f"/admin?library=1&section={cat}").json
            self.assertGreaterEqual(len(data["dirs"]), n)
            for d in data["dirs"]:
                for ext in (".png", ".wbmp"):
                    self.assertTrue(Path("static/categories", d["icon"] + ext).exists())
        self.assertEqual([len(labels.NAMES[k]) for k in (2, 3)], [63, 112])
        group = labels.PLATFORMS["sdt"]
        packages = {
            f"Темы/{group}/{d}/Test{i}.sdt": self.package_bytes({"test.stc": str(i)})
            for i, d in enumerate(labels.THEMES[group])
        }
        packages["Blue_240x320.nth"] = self.package_bytes(
            {"theme_descriptor.xml": "<theme/>"}
        )
        packages["Old.sis"] = b"12345678" + bytes.fromhex("19040010") + b"test"
        packages["UIQ.utz"] = self.package_bytes({"Theme.xml": "<theme/>"})
        self.post(
            "/admin",
            op="upload",
            id=6,
            kind=6,
            preserve=1,
            files=(io.BytesIO(self.package_bytes(packages)), "themes.zip"),
        )
        with connect() as db:
            self.assertEqual(
                db.execute(
                    "select count(distinct music_dir) from files where cat=6 and ext='sdt' and size='132x176'"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                db.execute(
                    "select count(*) from files where cat=6 and ext in ('sis','nth','utz') and music_dir is not null"
                ).fetchone()[0],
                3,
            )
            other = db.execute(
                "select id from music_dirs where section=2 limit 1"
            ).fetchone()[0]
        self.assertIn("siemens.png", self.client.get("/files?c=6&v=x").text)
        self.assertEqual(
            self.post(
                "/admin?library=1&section=6",
                action="move",
                source=0,
                target=other,
                all=1,
            ).status_code,
            400,
        )
        content = self.package_bytes(
            {"Романы/Автор/Книга.txt": "Тестовая книга. " * 40}
        )
        self.post(
            "/admin", op="books", preserve=1, books=(io.BytesIO(content), "books.zip")
        )
        with connect() as db:
            book = db.execute("select music_dir,collection from books").fetchone()
            self.assertEqual(book[1], "Романы / Автор")
        self.assertIn(
            "Книга", self.client.get(f"/books?by=folders&node={book[0]}").text
        )
        self.assertEqual(
            self.post(
                "/admin?library=1&section=0",
                action="move",
                source=book[0],
                target=0,
                all=1,
            ).status_code,
            200,
        )
        with connect() as db:
            self.assertEqual(
                db.execute("select collection from books").fetchone()[0], ""
            )

    def test_z_symbian_collection_and_release(self):
        import collections_map as labels
        import music

        self.admin()
        name = next(n for n in labels.NAMES[3] if n.endswith(".zip"))
        package = self.package_bytes({"readme.txt": "Первый выпуск"})
        collection = self.package_bytes({name: package, "skip.txt": "ignored"})
        with zipfile.ZipFile(io.BytesIO(collection)) as archive, connect() as db:
            tracks, counts, ignored, _ = music.scan(archive, [], 3)
            self.assertEqual((dict(counts), ignored), ({labels.NAMES[3][name]: 1}, 1))
            self.assertEqual(music.publish(db, archive, tracks, 0, 0, 3)["added"], 1)
            row = db.execute(
                "select * from files where original_name=?", (name,)
            ).fetchone()
        self.assertEqual(row["ext"], "zip")
        new = self.package_bytes({"readme.txt": "Второй выпуск"})
        response = self.post(
            "/admin",
            op="release",
            id=row["id"],
            expected=row["hash"],
            version="2.0",
            release=(io.BytesIO(new), "v2.zip"),
        )
        self.assertEqual(response.status_code, 303)
        self.assertIn("2.0", self.client.get(f"/f/{row['id']}?v=x").text)
        with self.client.get(f"/d/{row['id']}.zip") as res:
            self.assertEqual(res.data, new)

    def test_z_apps_tree_and_content_api(self):
        import directories

        with connect() as db:
            origin = directories.folder(db, ["Тест приложений"], 2)
            target = directories.folder(db, ["Тест Symbian", "Интернет"], 3)
            i = db.execute(
                """insert into files(cat,music_dir,title,body,ext,hash,bytes,info,downloads)
                values(2,?,'Тестовая карточка','', 'sisx','test-agent-card',2048,'Symbian 9+',17)""",
                (origin,),
            ).lastrowid
        try:
            base = "/api/catalog/v1"
            self.assertEqual(self.client.get(base + "/tree").status_code, 404)
            with patch.dict(
                os.environ,
                {"CATALOG_API_TOKEN": "test-agent-key", "DOMAIN": "test.invalid"},
            ):
                headers = {"Authorization": "Bearer test-agent-key"}

                def get(path, **kwargs):
                    return self.client.get(
                        base + path, base_url="https://test.invalid", **kwargs
                    )

                self.assertEqual(get("/tree").status_code, 401)
                self.assertEqual(
                    self.client.get(base + "/tree", headers=headers).status_code, 403
                )
                self.assertIn(
                    target,
                    [d["id"] for d in get("/tree", headers=headers).json["folders"]],
                )

                def patch_card(data):
                    return self.client.patch(
                        base + f"/files/{i}",
                        base_url="https://test.invalid",
                        headers=headers,
                        json=data,
                    )

                self.assertEqual(
                    patch_card({"section": 1, "folder": target}).status_code, 400
                )
                self.assertEqual(
                    patch_card(
                        {"section": 3, "folder": target, "size": "bad"}
                    ).status_code,
                    400,
                )
                self.assertEqual(
                    get(f"/files/{i}", headers=headers).json["music_dir"], origin
                )
                card = patch_card(
                    {
                        "section": 3,
                        "folder": target,
                        "body": "Описание программы",
                        "developer": "Publisher",
                        "size": "320×240",
                        "variant": "1.2",
                    }
                ).json
                self.assertEqual(
                    (card["cat"], card["music_dir"], card["size"], card["downloads"]),
                    (3, target, "320x240", 17),
                )
                self.assertEqual(
                    get(
                        "/files",
                        headers=headers,
                        query_string={"section": 3, "folder": target},
                    ).json["items"][0]["id"],
                    i,
                )

                def upload_picture():
                    return self.client.post(
                        base + f"/files/{i}/screenshots",
                        base_url="https://test.invalid",
                        headers=headers,
                        data={
                            "image": (
                                io.BytesIO(Path("seed/fog.jpg").read_bytes()),
                                "s.jpg",
                            )
                        },
                    )

                self.assertEqual(upload_picture().status_code, 201)
                self.assertEqual(upload_picture().status_code, 200)
                self.assertEqual(
                    len(get(f"/files/{i}", headers=headers).json["screenshots"]), 1
                )
            for mode in ("h", "x"):
                body = self.client.get(f"/f/{i}?v={mode}").text
                for text in (
                    "Скачать SISX",
                    "Описание программы",
                    "Publisher",
                    "320x240",
                    "17",
                    "Скриншот",
                ):
                    self.assertIn(text, body)
                self.assertNotIn("Скачать JAR", body)
            root = self.client.get("/files?c=3&v=x").text
            self.assertNotIn("Обычный каталог", root)
            self.assertNotIn('name="q"', root)
            self.assertIn("Поиск", root)
            self.assertIn("Главная", root)
            self.assertEqual(
                self.client.get("/files?c=3&browse=1&v=x").status_code, 302
            )
            for mode in ("h", "x", "w"):
                results = self.client.get(f"/search?c=3&v={mode}").text
                self.assertIn('name="q"', results)
                self.assertIn('name="c" value="3"', results)
            self.admin()
            r = self.post(
                "/admin?move_files=1",
                files=f"[{i}]",
                section=3,
                source=target,
                target_section=2,
                target_folder=origin,
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json, {"moved": 1})
            with connect() as db:
                self.assertEqual(
                    tuple(
                        db.execute(
                            "select cat,music_dir,downloads from files where id=?", (i,)
                        ).fetchone()
                    ),
                    (2, origin, 17),
                )
        finally:
            with connect() as db:
                db.execute("delete from files where id=?", (i,))
                db.execute(
                    "delete from music_dirs where id in (?,?) or (name='Тест Symbian' and section=3)",
                    (origin, target),
                )

    def test_application_card_developer_link_filters_the_catalog(self):
        import directories

        with connect() as db:
            folder = directories.folder(db, ["Тест разработчика"], 2)
            first = db.execute(
                """insert into files(cat,title,ext,hash,bytes,info,developer)
                   values(2,'Подходящая утилита','jar','test-app-developer-hit',2048,'', 'Test Studio')"""
            ).lastrowid
            db.execute(
                """insert into files(cat,title,ext,hash,bytes,info)
                   values(2,'Другая утилита','jar','test-app-developer-other',2048,'')"""
            )
        try:
            for location in (None, folder):
                with connect() as db:
                    db.execute(
                        "update files set music_dir=? where id=?", (location, first)
                    )
                for mode in ("h", "x"):
                    with self.subTest(folder=location, version=mode):
                        card = self.client.get(f"/f/{first}?v={mode}").text
                        self.assertIsNotNone(
                            match := re.search(r"dev=([a-f0-9]{16})", card)
                        )
                        results = self.client.get(f"/files?c=2&dev={match[1]}&v={mode}")
                        self.assertEqual(results.status_code, 200)
                        self.assertIn(f"/f/{first}", results.text)
                        self.assertIn("Подходящая утилита", results.text)
                        self.assertNotIn("Другая утилита", results.text)
        finally:
            with connect() as db:
                db.execute("delete from files where hash like 'test-app-developer-%'")
                db.execute("delete from music_dirs where id=?", (folder,))

    def test_api_publishes_3gp_with_screenshots_and_deletes_it(self):
        import hashlib

        import directories
        from catalog import ROOT

        filename = "api-short.3gp"
        raw = Path("seed/air.3gp").read_bytes() + b"\0\0\0\x10freeapi-clip"
        digest = hashlib.sha256(raw).hexdigest()
        with connect() as db:
            folder = directories.folder(db, ["Видео из API"], 8)
            wrong = directories.folder(db, ["Папка тем для теста"], 6)
        api = "/api/catalog/v1"
        client = self.client
        headers = {"Authorization": "Bearer test-video-key"}

        def upload(image, *, node=folder, video=raw):
            return client.post(
                api + "/videos",
                headers=headers,
                data={
                    "video": (io.BytesIO(video), filename),
                    "images": (io.BytesIO(image), "frame.jpg"),
                    "folder": str(node),
                    "title": "Короткий ролик",
                    "body": "Вечерний эфир",
                    "genre": "Приколы",
                },
            )

        try:
            frame = Path("seed/fog.jpg").read_bytes()
            with patch.dict(os.environ, {"CATALOG_API_TOKEN": "test-video-key"}):
                self.assertEqual(
                    upload(frame, video=b"\0\0\0\x10ftyp3gp4bad").status_code, 400
                )
                self.assertEqual(upload(b"not an image").status_code, 400)
                self.assertEqual(upload(frame, node=wrong).status_code, 400)
                self.assertFalse((ROOT / digest).exists())
                response = upload(frame)
                self.assertEqual(response.status_code, 201, response.json)
                video = response.json
                key = video["id"]
                self.assertEqual(response.headers["Location"], f"{api}/files/{key}")
                self.assertEqual(
                    (video["cat"], video["music_dir"], video["size"]),
                    (8, folder, "176x144"),
                )
                self.assertEqual(video["body"], "Вечерний эфир")
                self.assertEqual(len(video["screenshots"]), 1)
                duplicate = upload(frame)
                self.assertEqual(
                    (duplicate.status_code, duplicate.json["id"]), (409, key)
                )
                self.assertTrue((ROOT / digest).exists())
                for mode in ("h", "x"):
                    card = client.get(f"/f/{key}?v={mode}")
                    self.assertIn("Вечерний эфир", card.text)
                    self.assertIn(video["screenshots"][0], card.text)
                    self.assertIn("Скачать 3GP", card.text)
                with client.get(f"/d/{key}.3gp") as download:
                    self.assertEqual(download.data, raw)
                    self.assertEqual(download.mimetype, "video/3gpp")
                self.assertEqual(client.delete(f"{api}/files/{key}").status_code, 401)
                self.assertEqual(
                    client.delete(f"{api}/files/{key}", headers=headers).status_code,
                    204,
                )
                self.assertEqual(
                    client.delete(f"{api}/files/{key}", headers=headers).status_code,
                    404,
                )
                self.assertEqual(client.get(video["screenshots"][0]).status_code, 404)
                self.assertEqual(client.get(f"/d/{key}.3gp").status_code, 404)
                self.assertFalse((ROOT / digest).exists())
        finally:
            with connect() as db:
                db.execute("delete from files where hash=?", (digest,))
                db.execute("delete from music_dirs where id in (?,?)", (folder, wrong))
            (ROOT / digest).unlink(missing_ok=True)

    def test_theme_cards_extract_embedded_previews_and_accept_manual_metadata(self):
        import directories
        from catalog import ROOT

        self.admin()
        archive = self.package_bytes(
            {
                "skin/theme_descriptor.xml": '<theme version="1.0" author="Studio"><wallpaper src="blue.png"/></theme>',
                "skin/blue.png": Path("seed/dusk.png").read_bytes(),
            }
        )
        result = self.post(
            "/admin",
            op="upload",
            id=6,
            kind=6,
            preserve=1,
            files=(io.BytesIO(archive), "style.nth"),
        )
        self.assertIn("Добавлено", result.text)
        with connect() as db:
            key, digest = db.execute(
                "select id,hash from files where original_name='style.nth'"
            ).fetchone()
            node = directories.folder(
                db, ["Nokia S40 (.nth)", "240x320 (Nokia 6300, 5310, 6233)"], 6
            )
            db.execute("update files set music_dir=? where id=?", (node, key))
            seed = db.execute(
                "select id from files where ext='thm' and cat=6 limit 1"
            ).fetchone()[0]
        try:
            guest = app.test_client()
            with guest.get(f"/theme-preview/{seed}") as preview:
                self.assertEqual(preview.mimetype, "image/jpeg")
            for mode in ("h", "x"):
                html = guest.get(f"/f/{key}?v={mode}").text
                for text in (
                    "О теме",
                    "Studio",
                    "Версия формата",
                    "Nokia 6300",
                    "Скачать NTH",
                    f"/theme-preview/{key}",
                ):
                    self.assertIn(text, html)
            with guest.get(f"/theme-preview/{key}") as preview:
                self.assertEqual(preview.status_code, 200)
                with Image.open(io.BytesIO(preview.data)) as frame:
                    self.assertLessEqual(max(frame.size), 220)
            response = self.post(
                "/admin",
                op="edit",
                id=key,
                stay=1,
                title="Проверка оформления",
                developer="Автор из CMS",
                variant="2.1",
                size="240×320",
                body="Описание оформления",
                pictures=(io.BytesIO(Path("seed/fog.jpg").read_bytes()), "shot.jpg"),
            )
            self.assertEqual(response.status_code, 303)
            body = guest.get(f"/f/{key}?v=x").text
            for text in (
                "Автор из CMS",
                "2.1",
                "240x320",
                "Описание оформления",
                "/image/",
            ):
                self.assertIn(text, body)
            self.assertNotIn(f"/theme-preview/{key}", body)
            self.assertNotIn(f"/theme-preview/{key}", guest.get(f"/f/{key}?v=w").text)
        finally:
            with connect() as db:
                db.execute("delete from files where id=?", (key,))
            (ROOT / digest).unlink(missing_ok=True)

    @patch.dict(os.environ, CATALOG_API_TOKEN="agent-tree")
    def test_catalog_folder_api(self):
        def call(method, path, status=200, **kwargs):
            r = self.client.open(
                "/api/catalog/v1" + path,
                method=method,
                headers={"Authorization": "Bearer agent-tree"},
                **kwargs,
            )
            self.assertEqual(r.status_code, status, r.text)
            return r.json if r.is_json else None

        section = call("POST", "/sections", 201, json={"name": "Новые мелодии"})["id"]
        call("PATCH", f"/sections/{section}", json={"name": "Рингтоны API"})

        def folder(name, parent=0):
            return call(
                "POST",
                "/folders",
                201,
                json={"section": section, "name": name, "parent": parent},
            )["id"]

        midi = folder("MIDI")
        poly = folder("Полифония", midi)
        mono = folder("Монофония", midi)
        rock = folder("Рок", midi)
        call("PATCH", f"/folders/{midi}", 400, json={"parent": poly})
        call("DELETE", f"/folders/{midi}", 400)
        call("DELETE", f"/sections/{section}", 409)
        call("DELETE", "/sections/1", 409)
        call(
            "POST", "/folders", 400, json={"section": 4, "parent": midi, "name": "Поп"}
        )
        with connect() as db:
            ids = [
                db.execute(
                    """insert into files(cat,music_dir,title,ext,hash,bytes)
                values(?,?,'Трек','mid',?,45)""",
                    (section, midi, "api-test-" + str(i)),
                ).lastrowid
                for i in range(2)
            ]
        try:
            data = {
                "section": section,
                "source": midi,
                "target": poly,
                "files": ids,
                "folders": [rock],
            }
            call("POST", "/move", 404, json=dict(data, files=ids + [999999999]))
            self.assertEqual(
                len(call("GET", f"/files?section={section}&folder={midi}")["items"]), 2
            )
            self.assertEqual(
                call("POST", "/move", json=data), {"files": 2, "folders": 1}
            )
            call("POST", "/move", 409, json=dict(data, folders=[]))
            call(
                "PATCH", f"/folders/{rock}", json={"parent": mono, "name": "Рок-н-ролл"}
            )
            for kind, key, path in (
                ("sections", section, "/"),
                ("folders", poly, f"/files?c={section}&folder={midi}"),
            ):
                endpoint = f"/{kind}/{key}/icon"
                call(
                    "PUT",
                    endpoint,
                    400,
                    data={"image": (io.BytesIO(b"bad"), "bad.png")},
                )
                url = call(
                    "PUT",
                    endpoint,
                    data={
                        "image": (
                            io.BytesIO(Path("static/club-logo.png").read_bytes()),
                            "logo.png",
                        )
                    },
                )["url"]
                with Image.open(io.BytesIO(self.client.get(url).data)) as image:
                    self.assertEqual(image.size, (16, 16))
                    self.assertEqual(image.mode, "RGBA")
                for mode in ("x", "h"):
                    self.assertIn(
                        url,
                        self.client.get(
                            path + ("&" if "?" in path else "?") + "v=" + mode
                        ).text,
                    )
                self.assertNotIn(
                    url,
                    self.client.get(
                        path + ("&" if "?" in path else "?") + "v=x&lite=1"
                    ).text,
                )
                call("DELETE", endpoint, 204)
                self.assertEqual(self.client.get(url).status_code, 404)
        finally:
            with connect() as db:
                db.execute("delete from files where cat=?", (section,))
            for key in (rock, mono, poly, midi):
                call("DELETE", f"/folders/{key}", 204)
            call("DELETE", f"/sections/{section}", 204)

    def test_wap_menu_art(self):
        for skin in ("red", "green", "blue", "dark", "gray"):
            response = self.client.get("/?v=x&skin=" + skin)
            ET.fromstring(response.data)
            path = f"static/scene-{skin}.png"
            self.assertIn(path, response.text)
            self.assertLess(Path(path).stat().st_size, 512)
            self.assertNotIn(path, self.client.get("/?v=x&lite=1&skin=" + skin).text)

    def test_nokia_composer_cards_in_all_modes(self):
        from test_nokia_composer import midi

        import directories
        from app import ROOT

        with connect() as db:
            root = directories.folder(db, ["MIDI Монофония"], 4)
            nested = directories.folder(db, ["MIDI Монофония", "Игры"], 4)
            key = db.execute(
                """insert into files(cat,title,hash,ext,bytes,music_dir)
                   values(4,'Мелодия Composer','nokia-test-midi','mid',100,?)""",
                (nested,),
            ).lastrowid
        path = ROOT / "nokia-test-midi"
        path.write_bytes(midi(*[(76, 240, 0)] * 55))
        card = f"/f/{key}"
        try:
            for mode in ("h", "x", "w"):
                self.assertIn("Код для Nokia", self.client.get(f"{card}?v={mode}").text)
                response = self.client.get(f"{card}/nokia?v={mode}")
                self.assertEqual(response.status_code, 200)
                self.assertIn("8e2", response.text)
                self.assertIn("38*", response.text)
                self.assertIn("125 BPM", response.text)
                if mode != "h":
                    ET.fromstring(response.data)
                if mode == "w":
                    self.assertLess(len(response.data), 1400)
                    self.assertIn("Далее", response.text)
                    self.assertIn(
                        "Nokia 3210", self.client.get(f"{card}/nokia?v=w&help=1").text
                    )
                else:
                    self.assertIn("Сокращённая версия", response.text)
            self.assertNotIn("38*", self.client.get(f"{card}/nokia?v=w&p=1").text)
            with connect() as db:
                db.execute("update files set restricted=1 where id=?", (key,))
            self.assertEqual(self.client.get(f"{card}/nokia?v=h").status_code, 404)
        finally:
            with connect() as db:
                db.execute("delete from files where id=?", (key,))
                db.execute("delete from music_dirs where id in (?,?)", (root, nested))
            path.unlink()

    def test_video_genre_catalog_in_html_and_xhtml(self):
        with connect() as db:
            key, old = db.execute(
                "select id,genre from files where cat=8 and ext='3gp' order by id limit 1"
            ).fetchone()
            db.execute("update files set genre='Юмор' where id=?", (key,))
        try:
            for mode in ("h", "x"):
                response = self.client.get(f"/files?v={mode}&c=8&genre=humor")
                self.assertEqual(response.status_code, 200)
                self.assertIn(f"/d/{key}.3gp", response.text)
            root = ET.fromstring(self.client.get("/files?v=x&c=8").data)
            self.assertTrue(root.findall(".//{*}span[@class='entry-count']"))
        finally:
            with connect() as db:
                db.execute("update files set genre=? where id=?", (old, key))

    def test_book_deletion_in_admin_and_agent_api(self):
        self.admin()
        fb2 = b"""<FictionBook><description><title-info><book-title>Deletion API</book-title>
        </title-info></description><body><section><p>original body</p></section></body></FictionBook>"""
        self.post(
            "/admin",
            op="books",
            books=[
                (io.BytesIO(fb2), "agent.fb2"),
                (io.BytesIO(b"first body"), "First batch.txt"),
                (io.BytesIO(b"second body"), "Second batch.txt"),
            ],
        )
        with connect() as db:
            key, first, second = [
                row[0] for row in db.execute("select id from books order by id")
            ]
            owner = db.execute("insert into users(name) values('Reader')").lastrowid
            db.executemany(
                "insert into favorites(owner,kind,target) values(?,'book',?)",
                [(owner, key), (owner, first)],
            )
        manager = "/admin?bq=&bs=title"
        body = self.client.get(manager).text
        self.assertIn("Удалить книгу", body)
        self.assertIn('value="delete_books"', body)
        self.assertEqual(
            self.post(
                manager, op="delete_books", selected=[first, second + 100]
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get(f"/books/{first}.txt").status_code, 200)
        result = self.post(manager, op="delete_books", selected=[first, second])
        self.assertEqual(result.status_code, 303)
        self.assertIn("bs=title", result.location)
        for i in (first, second):
            self.assertEqual(self.client.get(f"/books/{i}.txt").status_code, 404)
        path = "/api/catalog/v1/books"
        with patch.dict(os.environ, {"CATALOG_API_TOKEN": "books-agent-key"}):
            self.assertEqual(self.client.delete(f"{path}/{key}").status_code, 401)
            headers = {"Authorization": "Bearer books-agent-key"}
            result = self.client.get(
                path, query_string={"q": "deletion api"}, headers=headers
            )
            self.assertEqual([book["id"] for book in result.json["items"]], [key])
            self.assertEqual(
                self.client.delete(f"{path}/{key}", headers=headers).status_code, 204
            )
            self.assertEqual(
                self.client.delete(f"{path}/{key}", headers=headers).status_code, 404
            )
        for ext in ("txt", "fb2", "jar", "jad"):
            self.assertEqual(self.client.get(f"/books/{key}.{ext}").status_code, 404)
        with connect() as db:
            for table, field in (
                ("favorites", "target"),
                ("pages", "book"),
                ("book_sources", "book"),
            ):
                self.assertEqual(
                    db.execute(
                        f"select count(*) from {table} where {field} in (?,?,?)",
                        (key, first, second),
                    ).fetchone()[0],
                    0,
                )
