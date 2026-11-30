import json
import unittest
import uuid
from unittest.mock import patch
from lantalk.discovery import Discovery, PeerTable, encode, decode, MAX_PEERS


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.own = str(uuid.uuid4())
        self.other = str(uuid.uuid4())
        self.table = PeerTable(self.own)

    def hello(self, peer=None, name="Mac"):
        return encode("hello", peer or self.other, name)

    def test_roundtrip_unicode(self):
        self.assertEqual(decode(self.hello(name="아이맥"))["name"], "아이맥")

    def test_call_port_and_legacy_peer(self):
        self.table.accept(encode("hello", self.other, "new", 54321), "192.168.0.2", 1)
        self.assertEqual(self.table.rows[self.other]["call_port"], 54321)
        legacy = decode(self.hello())
        legacy.pop("call_port")
        self.assertEqual(decode(json.dumps(legacy).encode())["call_port"], 0)

    def test_invalid(self):
        for data in (b"not json", b"[]", b"null", b"\xff", b"x" * 1025,
                     b'{"app":"other"}'):
            with self.subTest(data=data[:20]), self.assertRaises(ValueError):
                decode(data)

    def test_bad_fields(self):
        original = decode(self.hello())
        for key, value in (("version", True), ("version", 2), ("kind", "call"),
                           ("call_port", True), ("call_port", -1), ("call_port", 65536),
                           ("id", "garbage"), ("name", 1), ("name", ""), ("name", "x" * 81)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                decode(json.dumps(dict(original, **{key: value})).encode())

    def test_self_excluded(self):
        self.table.accept(self.hello(self.own), "127.0.0.1", 1)
        self.assertFalse(self.table.rows)

    def test_dedupe_and_source_ip(self):
        self.table.accept(self.hello(), "192.168.0.2", 1)
        self.table.accept(self.hello(name="new"), "192.168.0.3", 2)
        self.assertEqual(len(self.table.rows), 1)
        self.assertEqual(self.table.rows[self.other]["ip"], "192.168.0.3")
        self.assertEqual(self.table.rows[self.other]["name"], "new")

    def test_same_name_distinct_sessions(self):
        self.table.accept(self.hello(), "192.168.0.2", 1)
        self.table.accept(self.hello(str(uuid.uuid4())), "192.168.0.3", 1)
        self.assertEqual(len(self.table.rows), 2)

    def test_expiry(self):
        self.table.accept(self.hello(), "192.168.0.2", 1)
        self.table.expire(7.9)
        self.assertEqual(len(self.table.rows), 1)
        self.table.expire(8)
        self.assertFalse(self.table.rows)

    def test_bye_source_and_removal(self):
        self.table.accept(self.hello(), "192.168.0.2", 1)
        bye = encode("bye", self.other, "Mac")
        self.table.accept(bye, "192.168.0.3", 2)
        self.assertTrue(self.table.rows)
        self.table.accept(bye, "192.168.0.2", 2)
        self.assertFalse(self.table.rows)

    def test_name_controls(self):
        self.assertEqual(decode(self.hello(name="Mac\n\x00"))["name"], "Mac")

    def test_bounded_table(self):
        for _ in range(MAX_PEERS + 5):
            self.table.accept(self.hello(str(uuid.uuid4())), "192.168.0.2", 1)
        self.assertEqual(len(self.table.rows), MAX_PEERS)

    def test_socket_failure_retry_and_cleanup(self):
        service = Discovery()
        with patch("lantalk.discovery.socket.socket", side_effect=OSError("denied")):
            for _ in range(2):
                service.start()
                service.close()
                self.assertEqual(service.snapshot()["state"], "검색 오류")
                self.assertEqual(service.snapshot()["error"], "denied")
                self.assertFalse(service.thread.is_alive())
        service.close()

    def test_snapshot_copy(self):
        service = Discovery()
        service.table.accept(self.hello(), "192.168.0.2", 1)
        service.snapshot()["peers"][0]["name"] = "changed"
        self.assertEqual(service.snapshot()["peers"][0]["name"], "Mac")
