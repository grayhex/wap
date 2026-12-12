import io
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from PIL import Image

workspace = tempfile.TemporaryDirectory()
os.environ.update(DATA=workspace.name, ADMIN_PASSWORD="not-a-real-password", DOMAIN="")
from app import app, connect, init


class Portal(unittest.TestCase):
    def setUp(self):
        app.testing = True
        self.client = app.test_client()
        with connect() as db:
            for t in ["attempts", "posts", "tickets", "users"]:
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
                "/sites",
                "/sites?group=4",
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
        self.assertIn("БЕСПЛАТНЫЕ ЗАГРУЗКИ", self.client.get("/").text)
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
        self.assertIn("X-plore", self.client.get("/sites?group=4").text)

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
        with patch.dict(os.environ, DOMAIN="signal.test"):
            self.assertEqual(phone.post("/admin", data={}).status_code, 403)
            self.assertTrue(phone.get("/").location.startswith("https://signal.test/"))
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
                "Телефон", self.client.get("/chat", base_url="https://signal.test").text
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
        self.assertIn("selected>Siemens ME45", self.client.get("/search").text)

    def test_ota_pixels(self):
        from logos import ota

        wbmp = bytes([0, 0, 72, 14, 128]) + bytes(125)
        self.assertEqual(ota(wbmp), bytes([0, 72, 14, 1, 127]) + bytes([255]) * 125)
        with self.assertRaises(ValueError):
            ota(wbmp[1:])
