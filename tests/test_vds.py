"""Compose config only in CI. No image downloads or daemon needed."""

import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.exceptions import BadRequest

from deploy import volume
from uploads import _video_slot, convert


@unittest.skipUnless(shutil.which("docker"), "Docker Compose v2 required")
class Vds(unittest.TestCase):
    def config(self, vds=True, radio=False):
        command = ["deploy/vds"] if vds else ["docker", "compose", "-f", "compose.yaml"]
        if radio:
            command.extend(["--profile", "wap"])
        # Never use the operator's .env or display secrets from rendered configuration.
        result = subprocess.check_output(
            [*command, "--env-file", "/dev/null", "config", "--format", "json"],
            env={
                "PATH": os.environ["PATH"],
                "HOME": os.environ.get("HOME", "/tmp"),
                "SECRET_KEY": "test-key",
                "ADMIN_PASSWORD": "test-admin",
                "COMPOSE_PROJECT_NAME": "test-club",
                "GPRS_FRONT": "172.29.111",
            },
        )
        return json.loads(result)

    def test_isolation(self):
        stack = self.config(radio=True)
        services = stack["services"]
        self.assertEqual(set(services), {"edge", "app", "feeds", "gateway", "wapbox"})
        bindings = [
            (name, port["host_ip"], str(port["published"]), port["target"])
            for name, spec in services.items()
            for port in spec.get("ports", [])
        ]
        self.assertEqual(bindings, [("edge", "127.0.0.1", "8091", 8091)])
        self.assertEqual(set(services["gateway"]["networks"]), {"radio"})
        self.assertEqual(services["wapbox"]["network_mode"], "service:gateway")
        self.assertEqual(set(services["app"]["networks"]), {"backend"})
        self.assertEqual(set(services["feeds"]["networks"]), {"outbound"})
        self.assertEqual(
            set(services["edge"]["networks"]), {"backend", "front", "radio"}
        )
        self.assertTrue(stack["networks"]["backend"]["internal"])
        self.assertTrue(stack["networks"]["radio"]["internal"])
        gateway = stack["networks"]["front"]["ipam"]["config"][0]["gateway"]
        self.assertEqual(gateway, "172.29.111.1")
        self.assertEqual(services["edge"]["environment"]["NGINX_IP"], gateway)
        self.assertNotIn("content", [v["source"] for v in services["feeds"]["volumes"]])
        self.assertIn("--workers=1", services["app"]["command"])
        for service in services.values():
            self.assertTrue(service["healthcheck"]["test"])
            self.assertIn("max-file", service["logging"]["options"])
            self.assertIn("max-size", service["logging"]["options"])
        self.assertLessEqual(
            sum(int(s["mem_limit"]) for s in services.values()), 800 * 1024**2
        )

    def test_optional_wap_and_standalone(self):
        self.assertEqual(set(self.config()["services"]), {"app", "edge", "feeds"})
        standalone = self.config(vds=False)["services"]
        self.assertEqual(
            {str(p["published"]) for p in standalone["edge"]["ports"]}, {"80", "443"}
        )


class Maintenance(unittest.TestCase):
    def test_conversion_is_serial(self):
        with _video_slot, self.assertRaisesRegex(BadRequest, "Уже идёт"):
            convert(io.BytesIO(), "mp4", "qcif")

    def test_restore(self):
        data = b"content"
        digest = hashlib.sha256(data).hexdigest()
        with (
            tempfile.TemporaryDirectory() as work,
            patch.object(volume, "root", Path(work, "target")),
        ):
            volume.root.mkdir()
            db = Path(work, "signal.db")
            with sqlite3.connect(db) as con:
                con.execute("create table files(hash,bytes,preview)")
                con.execute("insert into files values(?,?,0)", (digest, len(data)))
            archive = io.BytesIO()
            with tarfile.open(fileobj=archive, mode="w:gz") as tar:
                tar.add(db, arcname="./signal.db")
                entry = tarfile.TarInfo("./" + digest)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
            archive.seek(0)
            volume.restore(archive)
            volume.check(full=True)
            with self.assertRaisesRegex(SystemExit, "не пуст"):
                volume.restore(archive)
            (volume.root / digest).write_bytes(b"damaged")
            with self.assertRaisesRegex(SystemExit, "контрольная сумма"):
                volume.check(full=True)

    def test_reject_unsafe_restore(self):
        with (
            tempfile.TemporaryDirectory() as work,
            patch.object(volume, "root", Path(work)),
        ):
            for name, kind in [
                ("../outside", tarfile.REGTYPE),
                ("/absolute", tarfile.REGTYPE),
                ("link", tarfile.SYMTYPE),
            ]:
                archive = io.BytesIO()
                with tarfile.open(fileobj=archive, mode="w:gz") as tar:
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    tar.addfile(entry)
                archive.seek(0)
                with self.assertRaisesRegex(SystemExit, "Недопустимый"):
                    volume.restore(archive)
