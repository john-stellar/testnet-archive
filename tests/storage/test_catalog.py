"""Exercise cataloged uploads and PostgreSQL persistence with no live bucket."""

from dataclasses import replace
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from object_storage import ObjectInfo
from storage_catalog import CatalogedS3Storage, StorageCatalog, StorageLocation


KEY = "2026-08-14/artifact"
LOCATION = StorageLocation("https://s3.example.test", "archive-dev",
                           "development/" + KEY, KEY, 3, "opaque-version")


class CatalogedStorageTest(unittest.TestCase):
    def setUp(self):
        self.storage = Mock()
        self.storage.client.meta.endpoint_url = LOCATION.endpoint
        self.storage.bucket = LOCATION.bucket
        self.storage.prefix = "development/"
        self.storage.put.return_value = ObjectInfo(KEY, 3, "opaque-version")
        self.catalog = Mock()
        self.wrapper = CatalogedS3Storage(self.storage, self.catalog)

    def test_success_records_exact_physical_key_and_version(self):
        source = io.BytesIO(b"abc")
        self.assertEqual(self.wrapper.put(KEY, source), self.storage.put.return_value)
        self.storage.put.assert_called_once_with(KEY, source)
        self.catalog.record.assert_called_once_with(LOCATION)

    def test_failed_upload_is_not_recorded(self):
        for error in (FileExistsError, OSError):
            self.storage.put.side_effect = error()
            with self.assertRaises(error):
                self.wrapper.put(KEY, io.BytesIO(b"abc"))
        self.catalog.record.assert_not_called()

    def test_catalog_failure_is_not_acknowledged(self):
        self.catalog.record.side_effect = OSError("database unavailable")
        with self.assertRaises(OSError):
            self.wrapper.put(KEY, io.BytesIO(b"abc"))
        self.storage.put.assert_called_once()
        self.catalog.record.assert_called_once()

    def test_replay_after_catalog_failure(self):
        self.storage.put_or_verify.return_value = ObjectInfo(KEY, 3, LOCATION.version_id)
        self.catalog.record.side_effect = [OSError("database unavailable"), LOCATION, LOCATION]
        with self.assertRaises(OSError):
            self.wrapper.put_or_verify(KEY, io.BytesIO(b"abc"))
        for _ in range(2):
            self.assertEqual(self.wrapper.put_or_verify(KEY, io.BytesIO(b"abc")),
                             self.storage.put_or_verify.return_value)
        self.assertEqual(self.catalog.record.call_count, 3)
        self.catalog.record.assert_called_with(LOCATION)
        self.storage.put.assert_not_called()

    def test_replay_conflict_does_not_record(self):
        self.storage.put_or_verify.side_effect = ValueError("SHA-256 mismatch")
        with self.assertRaises(ValueError):
            self.wrapper.put_or_verify(KEY, io.BytesIO(b"abc"))
        self.catalog.record.assert_not_called()

    def test_invalid_location(self):
        for changes in ({"endpoint": "https://user:password@example.test"},
                        {"object_key": "../outside"}, {"size_bytes": -1},
                        {"version_id": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(LOCATION, **changes)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_POSTGRES_DSN"), "PostgreSQL integration service not configured")
class PostgresCatalogTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.connection = psycopg.connect(os.environ["ARCHIVE_TEST_POSTGRES_DSN"])
        self.addCleanup(self.connection.close)
        self.catalog = StorageCatalog(self.connection)
        self.catalog.initialize()
        with self.connection.transaction():
            self.connection.execute("TRUNCATE archive_storage_objects")

    def test_persistence_retries_conflicts_and_multiple_replicas(self):
        import psycopg
        self.catalog.record(LOCATION)
        self.catalog.record(LOCATION)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.catalog.record(replace(LOCATION, version_id="different"))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.catalog.record(replace(LOCATION, size_bytes=4))
        replica = replace(LOCATION, bucket="archive-replica", version_id=None)
        self.catalog.record(replica)
        with psycopg.connect(os.environ["ARCHIVE_TEST_POSTGRES_DSN"]) as other:
            self.assertEqual(StorageCatalog(other).locations(KEY), [LOCATION, replica])
            self.assertEqual(StorageCatalog(other).locations("other"), [])
            self.assertEqual(other.execute("SELECT COUNT(*) FROM archive_storage_objects").fetchone(), (2,))

    def test_upload_to_catalog_integration(self):
        storage = Mock()
        storage.client.meta.endpoint_url = LOCATION.endpoint
        storage.bucket = LOCATION.bucket
        storage.prefix = "development/"
        storage.put.return_value = ObjectInfo(KEY, 3, LOCATION.version_id)
        CatalogedS3Storage(storage, self.catalog).put(KEY, io.BytesIO(b"abc"))
        self.assertEqual(self.catalog.locations(KEY), [LOCATION])
