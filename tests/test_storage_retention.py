"""Offline retention-configuration contract tests."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from storage_retention import ensure_versioning


class StorageRetentionTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.target = {"Bucket": "archive-production",
                       "ExpectedBucketOwner": "123456789012"}

    def check(self, *, apply=False):
        return ensure_versioning(self.client, "archive-production",
                                 "123456789012", apply=apply)

    def test_already_enabled_is_idempotent(self):
        self.client.get_bucket_versioning.return_value = {"Status": "Enabled"}
        for apply in (False, True):
            self.assertEqual(self.check(apply=apply), {
                "bucket": "archive-production", "versioning": "Enabled",
                "changed": False})
        self.client.put_bucket_versioning.assert_not_called()
        self.client.get_bucket_versioning.assert_called_with(**self.target)

    def test_check_fails_closed_without_writing(self):
        for response in ({}, {"Status": "Suspended"}, {"Status": "Unknown"}):
            self.client.get_bucket_versioning.return_value = response
            with self.assertRaises(ValueError):
                self.check()
        self.client.put_bucket_versioning.assert_not_called()

    def test_enable_and_read_back(self):
        for before in ({}, {"Status": "Suspended"}):
            with self.subTest(before=before):
                self.client.reset_mock()
                self.client.get_bucket_versioning.side_effect = [
                    before, {"Status": "Enabled"}]
                self.assertTrue(self.check(apply=True)["changed"])
                self.client.put_bucket_versioning.assert_called_once_with(
                    **self.target, VersioningConfiguration={"Status": "Enabled"})
                self.assertEqual(self.client.get_bucket_versioning.call_count, 2)

    def test_unconfirmed_write_fails(self):
        self.client.get_bucket_versioning.side_effect = [{}, {}]
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            self.check(apply=True)

    def test_provider_errors_are_not_hidden(self):
        self.client.get_bucket_versioning.side_effect = OSError("denied")
        with self.assertRaises(OSError):
            self.check(apply=True)
        self.client.put_bucket_versioning.assert_not_called()
        self.client.get_bucket_versioning.side_effect = None
        self.client.get_bucket_versioning.return_value = {}
        self.client.put_bucket_versioning.side_effect = OSError("denied")
        with self.assertRaises(OSError):
            self.check(apply=True)
        self.assertEqual(self.client.get_bucket_versioning.call_count, 2)

    def test_invalid_targets_never_contact_provider(self):
        for bucket, owner in (("bad/bucket", "123456789012"),
                              ("archive-production", "wrong")):
            with self.assertRaises(ValueError):
                ensure_versioning(self.client, bucket, owner, apply=True)
        self.client.get_bucket_versioning.assert_not_called()
        self.client.put_bucket_versioning.assert_not_called()

    def test_unknown_status_never_writes_even_with_apply(self):
        self.client.get_bucket_versioning.return_value = {"Status": "Unknown"}
        with self.assertRaises(ValueError):
            self.check(apply=True)
        self.client.put_bucket_versioning.assert_not_called()
