"""Offline deployment configuration checks using only synthetic values."""

from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from tools.public.environment import (
    validate_download_origin, validate_public_api_environment,
)
from tools.storage_environment import storage_settings


ROOT = Path(__file__).resolve().parents[2]
DSN = "postgresql://reader:synthetic-private-value@db.example.test/archive"


class EnvironmentValidationTest(unittest.TestCase):
    def test_optional_database_features_remain_disabled(self):
        settings = validate_public_api_environment({"TESTNET_ARCHIVE_PUBLIC_DSN": ""})
        self.assertIsNone(settings.public_dsn)
        self.assertIsNone(settings.search_dsn)
        self.assertIsNone(settings.evidence_dsn)

    @unittest.skipUnless(find_spec("psycopg"), "requires optional PostgreSQL driver")
    def test_valid_connection_settings_do_not_connect(self):
        with patch("psycopg.connect") as connect:
            settings = validate_public_api_environment({
                "TESTNET_ARCHIVE_PUBLIC_DSN": DSN,
                "TESTNET_ARCHIVE_PUBLIC_SEARCH_DSN": "host=search.example.test dbname=archive",
                "ARCHIVE_EVIDENCE_DSN": DSN,
            })
        connect.assert_not_called()
        self.assertEqual(settings.public_dsn, DSN)
        self.assertEqual(settings.evidence_dsn, DSN)
        self.assertNotIn("synthetic-private-value", repr(settings))

    @unittest.skipUnless(find_spec("psycopg"), "requires optional PostgreSQL driver")
    def test_invalid_dsn_errors_only_identify_setting(self):
        for name in ("TESTNET_ARCHIVE_PUBLIC_DSN",
                     "TESTNET_ARCHIVE_PUBLIC_SEARCH_DSN", "ARCHIVE_EVIDENCE_DSN"):
            for value in ("   ", "invalid=synthetic-private-value", "host='unterminated"):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ValueError) as caught:
                        validate_public_api_environment({name: value})
                    self.assertIn(name, str(caught.exception))
                    self.assertNotIn(value, str(caught.exception))
                    self.assertTrue(caught.exception.__suppress_context__ or not caught.exception.__context__)

    def test_invalid_numeric_settings_fail_before_connections(self):
        for env in (
            {"TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS": "0"},
            {"TESTNET_ARCHIVE_DB_POOL_MAX_SIZE": "0"},
            {"TESTNET_ARCHIVE_DB_POOL_MIN_SIZE": "5", "TESTNET_ARCHIVE_DB_POOL_MAX_SIZE": "4"},
        ):
            driver = Mock()
            with self.subTest(env=env), patch.dict(sys.modules, {"psycopg": driver}):
                with self.assertRaises(ValueError):
                    validate_public_api_environment(env)
                driver.connect.assert_not_called()

    def test_download_origin_validation(self):
        self.assertEqual(validate_download_origin("https://archive.example.test/").hostname,
                         "archive.example.test")
        for origin in (None, "", "http://archive.example.test", "https://localhost",
                       "https://user:synthetic-private-value@archive.example.test",
                       "https://archive.example.test:bad", "https://archive.example.test/path",
                       "https://archive.example.test?q=private", "https://archive.example.test\n",
                       "https://aws-public-blockchain.s3.amazonaws.com"):
            with self.subTest(origin=origin), self.assertRaises(ValueError) as caught:
                validate_download_origin(origin)
            self.assertNotIn("synthetic-private-value", str(caught.exception))

    def test_storage_validation_without_creating_client(self):
        env = {"TESTNET_ARCHIVE_STORAGE_ENVIRONMENT": "development",
               "TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_BUCKET": "archive-development"}
        with patch("tools.storage_environment.S3ObjectStorage.connect") as connect:
            bucket, settings = storage_settings(env)
            self.assertEqual(bucket, "archive-development")
            self.assertEqual(settings["prefix"], "development")
            for suffix, value in (("ENDPOINT", "https://user:synthetic-private-value@host"),
                                  ("ENDPOINT", "https://host:bad"),
                                  ("ADDRESSING_STYLE", "invalid"),
                                  ("BUCKET", "archive-production")):
                with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                    storage_settings(dict(env, **{"TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_" + suffix: value}))
            connect.assert_not_called()

    def test_cli_exit_status_and_redaction(self):
        command = [sys.executable, str(ROOT / "tools/validate-environment.py"), "download"]
        valid = subprocess.run(command, cwd=ROOT, env={
            "ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN": "https://archive.example.test",
        }, capture_output=True, text=True, check=False)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        invalid = subprocess.run(command, cwd=ROOT, env={
            "ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN": "https://user:synthetic-private-value@host",
        }, capture_output=True, text=True, check=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN", invalid.stderr)
        self.assertNotIn("synthetic-private-value", invalid.stdout + invalid.stderr)


if __name__ == "__main__":
    unittest.main()
