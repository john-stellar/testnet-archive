"""Offline tests for preserving completed archive objects and versions."""

import unittest
from unittest.mock import Mock

from botocore.exceptions import ClientError
from tools.storage.retention import ensure_archive_retention, ensure_lifecycle_safe


class LifecycleRetentionTest(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.get_bucket_versioning.return_value = {"Status": "Enabled"}
        self.target = {"Bucket": "archive-production",
                       "ExpectedBucketOwner": "123456789012"}

    def check(self, **kwargs):
        return ensure_archive_retention(self.client, "archive-production",
                                        "123456789012", **kwargs)

    def rules(self, *rules):
        self.client.get_bucket_lifecycle_configuration.return_value = {"Rules": list(rules)}

    def test_no_configuration(self):
        self.client.get_bucket_lifecycle_configuration.side_effect = ClientError(
            {"Error": {"Code": "NoSuchLifecycleConfiguration"}},
            "GetBucketLifecycleConfiguration")
        self.assertEqual(self.check()["lifecycle"], "not-configured")
        self.client.get_bucket_lifecycle_configuration.assert_called_once_with(**self.target)
        self.client.put_bucket_versioning.assert_not_called()

    def test_safe_rules(self):
        self.rules({"Status": "Disabled", "Expiration": {"Days": 1}},
                   {"Status": "Enabled", "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}},
                   {"Status": "Enabled", "Transitions": [{"Days": 30, "StorageClass": "GLACIER"}]},
                   {"Status": "Enabled", "NoncurrentVersionTransitions": [{"NoncurrentDays": 30, "StorageClass": "GLACIER"}]})
        self.assertEqual(self.check()["lifecycle"], "no-enabled-expiration")
        self.client.put_bucket_lifecycle_configuration.assert_not_called()
        self.client.delete_bucket_lifecycle.assert_not_called()

    def test_all_enabled_expiration_is_unsafe(self):
        for action in ({"Expiration": {"Days": 1}},
                       {"Expiration": {"Date": "2030-01-01"}},
                       {"Expiration": {"ExpiredObjectDeleteMarker": True}},
                       {"NoncurrentVersionExpiration": {"NoncurrentDays": 30, "NewerNoncurrentVersions": 2}},
                       {"UnknownAction": {}}):
            with self.subTest(action=action):
                self.rules({"Status": "Enabled", "Filter": {"Prefix": "scratch/"}, **action})
                with self.assertRaisesRegex(ValueError, "Unsafe lifecycle rule"):
                    self.check(apply=True)
        self.client.put_bucket_versioning.assert_not_called()
        self.client.put_bucket_lifecycle_configuration.assert_not_called()

    def test_unknown_or_malformed_response_fails_closed(self):
        for response in ({}, None, {"Rules": None}, {"Rules": [{}]},
                         {"Rules": [{"Status": "Unknown"}]}, {"Rules": [None]}):
            with self.subTest(response=response):
                self.client.get_bucket_lifecycle_configuration.return_value = response
                with self.assertRaises(ValueError):
                    self.check()
        self.client.put_bucket_versioning.assert_not_called()

    def test_provider_errors_propagate(self):
        for code in ("AccessDenied", "NoSuchBucket", "NotImplemented"):
            self.client.get_bucket_lifecycle_configuration.side_effect = ClientError(
                {"Error": {"Code": code}}, "GetBucketLifecycleConfiguration")
            with self.assertRaises(ClientError):
                self.check(apply=True)
        self.client.put_bucket_versioning.assert_not_called()

    def test_recheck_after_versioning_change(self):
        self.client.get_bucket_versioning.side_effect = [{}, {"Status": "Enabled"}]
        self.client.get_bucket_lifecycle_configuration.side_effect = [
            {"Rules": []}, {"Rules": [{"Status": "Enabled", "Expiration": {"Days": 1}}]}]
        with self.assertRaisesRegex(ValueError, "Unsafe lifecycle rule"):
            self.check(apply=True)
        self.assertEqual(self.client.get_bucket_lifecycle_configuration.call_count, 2)
        self.client.put_bucket_versioning.assert_called_once()

    def test_invalid_owner_never_contacts_provider(self):
        with self.assertRaises(ValueError):
            ensure_lifecycle_safe(self.client, "archive-production", "invalid")
        self.client.get_bucket_lifecycle_configuration.assert_not_called()
