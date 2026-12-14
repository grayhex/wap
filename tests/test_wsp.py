"""Deployment probes must work after changes in the CMS."""

import sqlite3
import unittest
from unittest.mock import patch

from wsp import live_paths, probe


class Wsp(unittest.TestCase):
    def test_public_catalog(self):
        with sqlite3.connect(":memory:") as db:
            db.executescript("""
                create table categories(id,restricted);
                create table files(id,cat,preview,restricted);
                create table hidden_feeds(kind);
                create table operators(id);
                insert into categories values (1,0),(4,0),(5,0);
                insert into files values (10,4,0,1),(182,4,0,0),(314,5,1,0);
                insert into hidden_feeds values ('stars');
                insert into operators values (42);
            """)
            paths = live_paths(db)
            self.assertIn("/f/182?v=w", paths)
            self.assertNotIn("/f/10?v=w", paths)
            self.assertIn("/pic/314.wbmp?ot=715", paths)
            self.assertIn("/operator/42.wbmp", paths)
            self.assertNotIn("/feeds/stars?v=w", paths)
            db.execute("delete from files where cat=4")
            db.execute("update categories set restricted=1 where id=5")
            remaining = live_paths(db)
            self.assertIn("/files?v=w&c=4&folder=0", remaining)
            self.assertFalse(any(p.startswith(("/f/", "/pic/")) for p in remaining))
            db.execute("update categories set restricted=1 where id=4")
            self.assertFalse(any("c=4" in p for p in live_paths(db)))

    @patch("wsp.socket.socket")
    def test_unexpected_gateway_status_fails(self, udp):
        udp.return_value.__enter__.return_value.recv.return_value = bytes([1, 4, 68])
        with self.assertRaisesRegex(
            AssertionError, r"/\?v=w: expected WSP 010420, got 010444"
        ):
            probe("wap.example.org", "127.0.0.1")
