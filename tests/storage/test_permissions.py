"""Offline regression tests for the archive storage permission boundaries."""

import unittest
from fnmatch import fnmatchcase

from tools.storage_permissions import anonymous_download_policy, storage_policies


class StoragePermissionsTest(unittest.TestCase):
    def setUp(self):
        self.private = "arn:aws:s3:::private-archive"
        self.public = "arn:aws:s3:::published-archive"
        self.policies = storage_policies("private-archive", "published-archive")

    def allowed(self, policy, action, resource, prefix=None):
        matched_allow = False
        for statement in policy["Statement"]:
            if action not in statement["Action"]:
                continue
            if not fnmatchcase(resource, statement["Resource"]):
                continue
            if "Condition" in statement:
                patterns = statement["Condition"]["StringLike"]["s3:prefix"]
                if prefix is None or not any(fnmatchcase(prefix, p) for p in patterns):
                    continue
            if statement["Effect"] == "Deny":
                return False
            matched_allow = True
        return matched_allow

    def test_role_boundaries(self):
        for role, readable, writable in (
            ("ingestion", {self.private}, {self.private}),
            ("publisher", {self.private, self.public}, {self.public}),
            ("download", {self.public}, set()),
        ):
            for bucket in (self.private, self.public):
                resource = bucket + "/testnet/2026-08-14/batch.xdr.zst"
                with self.subTest(role=role, bucket=bucket):
                    policy = self.policies[role]
                    self.assertEqual(self.allowed(policy, "s3:GetObject", resource),
                                     bucket in readable)
                    for action in ("s3:PutObject", "s3:AbortMultipartUpload"):
                        self.assertEqual(self.allowed(policy, action, resource),
                                         bucket in writable)
                        for other in ("/testnet-private/file", "/unrelated/file"):
                            self.assertFalse(self.allowed(policy, action, bucket + other))
                    for action in ("s3:DeleteObject", "s3:DeleteObjectVersion",
                                   "s3:PutObjectAcl", "s3:PutObjectRetention",
                                   "s3:BypassGovernanceRetention", "s3:PutBucketPolicy",
                                   "s3:GetObjectVersion"):
                        self.assertFalse(self.allowed(policy, action, resource))
                    self.assertFalse(self.allowed(policy, "s3:GetObject",
                                                  bucket + "/testnet-private/file"))
                    self.assertFalse(self.allowed(policy, "s3:GetObject",
                                                  bucket + "/unrelated/file"))

    def test_explicit_denials_override_broader_grants(self):
        object_actions = ("s3:DeleteObject", "s3:DeleteObjectVersion",
                          "s3:BypassGovernanceRetention", "s3:PutObjectRetention",
                          "s3:PutObjectLegalHold")
        bucket_actions = ("s3:DeleteBucket", "s3:PutLifecycleConfiguration",
                          "s3:PutBucketVersioning", "s3:PutBucketObjectLockConfiguration")
        for role, policy in self.policies.items():
            for bucket in (self.private, self.public):
                for resource, actions in (
                    (bucket, bucket_actions),
                    (bucket + "/testnet/old-reset/batch.xdr.zst", object_actions),
                    (bucket + "/testnet/new-reset/manifest.json", object_actions),
                ):
                    for action in actions:
                        with self.subTest(role=role, action=action, resource=resource):
                            broader = {"Statement": [
                                {"Effect": "Allow", "Action": [action],
                                 "Resource": resource},
                                *policy["Statement"],
                            ]}
                            self.assertFalse(self.allowed(broader, action, resource))
            self.assertFalse(any(
                s["Effect"] == "Deny" and "s3:AbortMultipartUpload" in s["Action"]
                for s in policy["Statement"]))

    def test_listing_is_private_and_prefix_restricted(self):
        for role, policy in self.policies.items():
            for bucket in (self.private, self.public):
                for prefix in (None, "", "testnet", "testnet-private/", "testnet/",
                               "testnet/2026-08-14/"):
                    self.assertEqual(self.allowed(policy, "s3:ListBucket", bucket, prefix),
                                     role == "ingestion" and bucket == self.private
                                     and prefix is not None and prefix.startswith("testnet/"))

    def test_anonymous_download_is_explicit_and_get_only(self):
        self.assertEqual(set(self.policies), {"ingestion", "publisher", "download"})
        for policy in self.policies.values():
            for statement in policy["Statement"]:
                self.assertNotIn("Principal", statement)
        policy = anonymous_download_policy("private-archive", "published-archive")
        self.assertEqual(policy["Statement"], [{
            "Effect": "Allow", "Action": ["s3:GetObject"],
            "Resource": self.public + "/testnet/*", "Principal": "*",
        }])
        self.assertFalse(self.allowed(policy, "s3:ListBucket", self.public, "testnet/"))
        self.assertFalse(self.allowed(policy, "s3:PutObject", self.public + "/testnet/x"))
        self.assertFalse(self.allowed(policy, "s3:AbortMultipartUpload", self.public + "/testnet/x"))
        self.assertFalse(self.allowed(policy, "s3:GetObject", self.private + "/testnet/x"))

    def test_invalid_configuration_fails_closed(self):
        for bucket in ("", "*", "a/b", "a:b", "ab", "a..b", "192.168.0.1"):
            with self.subTest(bucket=bucket), self.assertRaises(ValueError):
                storage_policies(bucket, "published-archive")
        with self.assertRaises(ValueError):
            storage_policies("same-bucket", "same-bucket")
        for prefix in ("", "*", "a?", "a/", "/a", "a//b", "a/../b", "a/${aws:username}"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                storage_policies("private-archive", "published-archive", prefix=prefix)
        policy = storage_policies("private-archive", "published-archive",
                                  prefix="archive/testnet")["download"]
        self.assertTrue(self.allowed(policy, "s3:GetObject",
                                     self.public + "/archive/testnet/reset/batch"))
        self.assertFalse(self.allowed(policy, "s3:GetObject",
                                      self.public + "/archive/testnet-old/batch"))
