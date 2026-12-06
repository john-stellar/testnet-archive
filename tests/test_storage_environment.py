"""Offline tests for explicit storage deployment isolation."""

import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import boto3
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from storage_environment import connect_storage


class StorageEnvironmentTest(unittest.TestCase):
    def setUp(self):
        self.env = {
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_BUCKET": "archive-production",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_ENDPOINT": "https://prod.example.test",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_REGION": "us-east-1",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_ADDRESSING_STYLE": "virtual",
            "TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_BUCKET": "archive-development",
            "TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_ENDPOINT": "https://dev.example.test",
            "TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_REGION": "auto",
        }
        self.selector = "TESTNET_ARCHIVE_STORAGE_ENVIRONMENT"

    def test_both_environments_isolate_the_same_object_key(self):
        client = boto3.client("s3", region_name="us-east-1",
                              endpoint_url="https://example.test",
                              aws_access_key_id="synthetic",
                              aws_secret_access_key="synthetic")
        self.addCleanup(client.close)
        key = "2026-08-14/batch.xdr.zst"
        with Stubber(client) as stub, patch("boto3.client", return_value=client) as factory:
            for deployment, host, region, style in (
                ("production", "prod", "us-east-1", "virtual"),
                ("development", "dev", "auto", "path"),
            ):
                self.env[self.selector] = deployment
                bucket = "archive-" + deployment
                remote_key = deployment + "/" + key
                stub.add_response("put_object", {"ServerSideEncryption": "AES256"}, {
                    "Bucket": bucket, "Key": remote_key, "Body": ANY,
                    "ContentLength": 1, "IfNoneMatch": "*",
                    "ServerSideEncryption": "AES256",
                })
                stub.add_response("get_object", {"Body": StreamingBody(io.BytesIO(b"x"), 1)},
                                  {"Bucket": bucket, "Key": remote_key})
                stub.add_response("list_objects_v2", {
                    "IsTruncated": False, "Contents": [{"Key": remote_key, "Size": 1}],
                }, {"Bucket": bucket, "Prefix": deployment + "/"})
                store = connect_storage(self.env)
                self.assertEqual(store.put(key, io.BytesIO(b"x")).key, key)
                self.assertEqual([row.key for row in store.list()], [key])
                kwargs = factory.call_args.kwargs
                self.assertEqual(kwargs["endpoint_url"], "https://" + host + ".example.test")
                self.assertEqual(kwargs["region_name"], region)
                self.assertEqual(kwargs["config"].s3["addressing_style"], style)
                self.assertNotIn("aws_access_key_id", kwargs)
            stub.assert_no_pending_responses()

    def test_missing_invalid_or_cross_environment_selection_fails_closed(self):
        with patch("boto3.client") as factory:
            for selection in (None, "", "prod", "Production", "staging"):
                env = dict(self.env)
                if selection is not None:
                    env[self.selector] = selection
                with self.subTest(selection=selection), self.assertRaises(ValueError):
                    connect_storage(env)
            for deployment, other in (("production", "development"),
                                      ("development", "production")):
                env = dict(self.env, **{self.selector: deployment})
                setting = "TESTNET_ARCHIVE_" + deployment.upper() + "_STORAGE_BUCKET"
                del env[setting]
                with self.assertRaises(ValueError):
                    connect_storage(env)
                for bucket in ("archive-" + other, "archive", "bad/bucket-" + deployment):
                    env[setting] = bucket
                    with self.assertRaises(ValueError):
                        connect_storage(env)
            factory.assert_not_called()

    def test_unselected_endpoint_is_not_used(self):
        env = {
            self.selector: "development",
            "TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_BUCKET": "archive-development",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_ENDPOINT": "https://prod.example.test",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_REGION": "us-west-2",
        }
        client = boto3.client("s3", region_name="us-east-1",
                              aws_access_key_id="synthetic",
                              aws_secret_access_key="synthetic")
        self.addCleanup(client.close)
        with patch("boto3.client", return_value=client) as factory:
            connect_storage(env)
            self.assertIsNone(factory.call_args.kwargs["endpoint_url"])
            self.assertEqual(factory.call_args.kwargs["region_name"], "us-east-1")

    def test_invalid_selected_endpoint_fails_before_client_creation(self):
        self.env[self.selector] = "development"
        self.env["TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_ENDPOINT"] = "http://dev.example.test"
        with patch("boto3.client") as factory, self.assertRaises(ValueError):
            connect_storage(self.env)
        factory.assert_not_called()
