"""Offline tests of the exact S3 policy scope and CLI validation."""

import fnmatch
import json
from pathlib import Path
import subprocess
import sys
import unittest

from tools.storage_policy import storage_policy


class StoragePolicyTest(unittest.TestCase):
    def test_reader_policy_is_exactly_scoped(self):
        policy = storage_policy("archive-bucket", "testnet/reset", "reader")
        self.assertEqual(policy, {
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Allow", "Action": "s3:ListBucket",
                 "Resource": "arn:aws:s3:::archive-bucket",
                 "Condition": {"StringLike": {"s3:prefix": "testnet/reset/*"}}},
                {"Effect": "Allow", "Action": "s3:GetObject",
                 "Resource": "arn:aws:s3:::archive-bucket/testnet/reset/*"},
                {"Effect": "Deny", "Action": [
                    "s3:DeleteObject", "s3:DeleteObjectVersion",
                    "s3:BypassGovernanceRetention", "s3:PutObjectRetention",
                    "s3:PutObjectLegalHold",
                ], "Resource": "arn:aws:s3:::archive-bucket/testnet/reset/*"},
                {"Effect": "Deny", "Action": [
                    "s3:DeleteBucket", "s3:PutLifecycleConfiguration",
                    "s3:PutBucketVersioning", "s3:PutBucketObjectLockConfiguration",
                ], "Resource": "arn:aws:s3:::archive-bucket"},
            ],
        })
        pattern = policy["Statement"][0]["Condition"]["StringLike"]["s3:prefix"]
        for allowed in ("testnet/reset/", "testnet/reset/2026-12"):
            self.assertTrue(fnmatch.fnmatchcase(allowed, pattern))
        for denied in ("", "testnet/", "testnet/reset", "testnet/reset-other/"):
            self.assertFalse(fnmatch.fnmatchcase(denied, pattern))

    def test_publisher_adds_only_conditional_put(self):
        reader = storage_policy("archive-bucket", "testnet", "reader")
        publisher = storage_policy("archive-bucket", "testnet/", "publisher")
        self.assertEqual(publisher["Statement"][:-1], reader["Statement"])
        self.assertEqual(publisher["Statement"][-1], {
            "Effect": "Allow", "Action": "s3:PutObject",
            "Resource": "arn:aws:s3:::archive-bucket/testnet/*",
            "Condition": {"StringEquals": {"s3:if-none-match": "*"}},
        })

    def test_deletion_denial_covers_only_archive_namespace(self):
        for role in ("reader", "publisher"):
            policy = storage_policy("archive-bucket", "testnet", role)
            denials = [s for s in policy["Statement"] if s["Effect"] == "Deny"]
            self.assertEqual(len(denials), 2)
            for reset in ("old-reset", "new-reset"):
                resource = f"arn:aws:s3:::archive-bucket/testnet/{reset}/manifest.json"
                self.assertTrue(fnmatch.fnmatchcase(resource, denials[0]["Resource"]))
            self.assertFalse(fnmatch.fnmatchcase(
                "arn:aws:s3:::archive-bucket/testnet-other/file",
                denials[0]["Resource"]))
            self.assertEqual(denials[1]["Resource"], "arn:aws:s3:::archive-bucket")

    def test_rejects_empty_or_policy_expanding_inputs(self):
        for prefix in ("", "/", "*", "testnet?", "testnet/*", "/testnet",
                       "testnet//reset", "testnet/..", "testnet//",
                       "testnet/${aws:username}", "testnet\\reset", "testnet\n"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                storage_policy("archive-bucket", prefix, "reader")
        for bucket in ("", "*", "a", "bucket/name", "bucket?", "bucket.name",
                       "bucket:other", "bucket\n", "BUCKET"):
            with self.subTest(bucket=bucket), self.assertRaises(ValueError):
                storage_policy(bucket, "testnet", "reader")
        with self.assertRaises(ValueError):
            storage_policy("archive-bucket", "testnet", "admin")

    def test_cli_outputs_only_policy_and_fails_closed(self):
        script = Path(__file__).resolve().parents[2] / "tools" / "storage/policy.py"
        command = [sys.executable, str(script), "--bucket", "archive-bucket",
                   "--role", "reader", "--prefix"]
        result = subprocess.run(command + ["testnet"], capture_output=True,
                                text=True, check=True)
        self.assertEqual(json.loads(result.stdout),
                         storage_policy("archive-bucket", "testnet", "reader"))
        result = subprocess.run(command + ["*"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
