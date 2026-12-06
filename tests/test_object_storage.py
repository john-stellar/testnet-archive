"""Offline contract coverage for provider-independent object storage."""

import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from object_storage import LocalObjectStorage, ObjectInfo, copy_objects


class MemoryStorage:
    """An unrelated implementation demonstrates structural adapter compatibility."""

    def __init__(self):
        self.objects = {}

    def head(self, key):
        if key not in self.objects:
            raise FileNotFoundError(key)
        return ObjectInfo(key, len(self.objects[key]))

    def open(self, key):
        self.head(key)
        return io.BytesIO(self.objects[key])

    def put(self, key, source):
        if key in self.objects:
            raise FileExistsError(key)
        self.objects[key] = source.read()
        return self.head(key)

    def list(self, prefix=""):
        return (self.head(key) for key in self.objects if key.startswith(prefix))


class ObjectStorageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = LocalObjectStorage(self.root)

    def test_stream_roundtrip_prefix_and_missing(self):
        key = "2026-05-01/batch.xdr.zst"
        payload = b"\x00\xff" * (1024 * 1024)
        incoming = io.BytesIO(payload)
        self.assertEqual(self.store.put(key, incoming), ObjectInfo(key, len(payload)))
        self.assertFalse(incoming.closed)
        self.assertEqual(self.store.head(key), ObjectInfo(key, len(payload)))
        with self.store.open(key) as outgoing:
            self.assertEqual(outgoing.read(), payload)
        self.store.put("2026-08-14/batch.xdr.zst", io.BytesIO(b""))
        self.assertEqual(list(self.store.list("2026-05-01/")), [ObjectInfo(key, len(payload))])
        self.assertEqual(len(list(self.store.list())), 2)
        for method in (self.store.open, self.store.head):
            with self.assertRaises(FileNotFoundError):
                method("absent/batch")

    def test_create_only_and_atomic_failure(self):
        key = "reset/artifact"
        self.store.put(key, io.BytesIO(b"original"))
        with self.assertRaises(FileExistsError):
            self.store.put(key, io.BytesIO(b"replacement"))

        class Broken(io.BytesIO):
            def read(self, size=-1):
                if self.tell():
                    raise OSError("interrupted")
                return super().read(1)

        with self.assertRaises(OSError):
            self.store.put("reset/incomplete", Broken(b"payload"))
        self.assertEqual(list(self.store.list()), [ObjectInfo(key, 8)])
        self.assertEqual(sorted(p.name for p in (self.root / "reset").iterdir()), ["artifact"])
        with self.store.open(key) as source:
            self.assertEqual(source.read(), b"original")

    def test_concurrent_publication_never_overwrites(self):
        import os
        link = os.link

        def publish_rival(stage, target):
            target.write_bytes(b"rival")
            link(stage, target)

        with patch("object_storage.os.link", side_effect=publish_rival):
            with self.assertRaises(FileExistsError):
                self.store.put("artifact", io.BytesIO(b"mine"))
        with self.store.open("artifact") as source:
            self.assertEqual(source.read(), b"rival")
        self.assertEqual(list(self.store.list()), [ObjectInfo("artifact", 5)])

    def test_unsafe_keys_and_symlinks(self):
        for key in ("", "/", "../outside", "a/../b", "a//b", "a/.", "a/",
                    "a\\b", "a\x00b", ".object-stage-forged"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.store.put(key, io.BytesIO(b"x"))
        with self.assertRaises(ValueError):
            list(self.store.list("../"))
        (self.root / "alias").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.store.put("alias/item", io.BytesIO(b"x"))
        (self.root / "file-alias").symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            self.store.open("file-alias")
        with self.assertRaises(FileExistsError):
            self.store.put("file-alias", io.BytesIO(b"x"))

    def test_transfer_between_unrelated_adapters(self):
        remote = MemoryStorage()
        remote.put("reset/artifact", io.BytesIO(b"bytes"))
        remote.put("reset/manifest", io.BytesIO(b"metadata"))
        keys = [entry.key for entry in remote.list("reset/")]
        copy_objects(remote, self.store, keys)
        restored = MemoryStorage()
        copy_objects(self.store, restored, keys)
        self.assertEqual(remote.objects, restored.objects)
        with self.assertRaises(FileExistsError):
            copy_objects(remote, self.store, keys)
