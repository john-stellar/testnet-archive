"""Exercise production connection requirements without contacting live services."""

from contextlib import contextmanager
from importlib.util import find_spec
import unittest
from unittest.mock import Mock, patch

from tools.storage import production


class ProductionConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.dsn = (
            "postgresql://archive:synthetic@db.example.test/archive"
            "?sslmode=verify-full"
        )
        self.env = {
            production.DSN_SETTING: self.dsn,
            production.ENVIRONMENT_SETTING: "production",
            "TESTNET_ARCHIVE_PRODUCTION_STORAGE_BUCKET": "archive-production",
        }

    @unittest.skipUnless(find_spec("psycopg"), "PostgreSQL driver not installed")
    def test_catalog_uses_verified_tls_and_bounded_connect(self):
        with patch.object(production, "connect_utc") as connect:
            self.assertIs(production.connect_production_catalog(self.env),
                          connect.return_value)
            connect.assert_called_once_with(
                self.dsn, sslmode="verify-full", gssencmode="disable",
                connect_timeout=5,
            )

    @unittest.skipUnless(find_spec("psycopg"), "PostgreSQL driver not installed")
    def test_rejects_incomplete_or_insecure_database_settings(self):
        invalid = (
            "", self.dsn.replace("verify-full", "require"),
            self.dsn.replace("?sslmode=verify-full", ""),
            "host=/tmp user=archive dbname=archive sslmode=verify-full",
            "user=archive dbname=archive sslmode=verify-full",
            "host=db.example.test user=archive sslmode=verify-full",
            "host=db.example.test dbname=archive sslmode=verify-full",
            "service=archive host=db.example.test user=archive "
            "dbname=archive sslmode=verify-full",
            "not a dsn synthetic",
        )
        with patch.object(production, "connect_utc") as connect:
            for value in invalid:
                with self.subTest(value=value):
                    with self.assertRaises(ValueError) as error:
                        production.connect_production_catalog(
                            dict(self.env, **{production.DSN_SETTING: value})
                        )
                    self.assertNotIn("synthetic", str(error.exception))
            connect.assert_not_called()

    def test_check_is_read_only_and_releases_database_before_storage(self):
        connection = Mock()
        store = Mock(bucket="archive-production", prefix="production/")
        released = []

        @contextmanager
        def database():
            yield connection
            released.append(True)

        def storage(env):
            self.assertEqual(released, [True])
            self.assertIs(env, self.env)
            return store

        with patch.object(production, "connect_production_catalog",
                          return_value=database()) as connect, patch.object(
                              production, "connect_storage", side_effect=storage):
            production.check_production(self.env)
            connect.assert_called_once_with(self.env)
        self.assertEqual(
            [entry.args[0] for entry in connection.execute.call_args_list],
            ["SET LOCAL statement_timeout = '5s'",
             "SELECT 1 FROM archive_storage_objects LIMIT 0"],
        )
        store.client.list_objects_v2.assert_called_once_with(
            Bucket="archive-production", Prefix="production/", MaxKeys=1,
        )
        store.client.close.assert_called_once_with()

    def test_invalid_storage_settings_fail_before_database_connection(self):
        with patch.object(production, "connect_production_catalog") as db, patch.object(
                production, "connect_storage") as storage:
            for env in (
                dict(self.env, **{production.ENVIRONMENT_SETTING: "development"}),
                dict(self.env, TESTNET_ARCHIVE_PRODUCTION_STORAGE_BUCKET="archive-development"),
            ):
                with self.assertRaises(ValueError):
                    production.check_production(env)
            db.assert_not_called()
            storage.assert_not_called()

    def test_database_failure_prevents_storage_check(self):
        with patch.object(production, "connect_production_catalog",
                          side_effect=OSError), patch.object(
                              production, "connect_storage") as storage:
            with self.assertRaises(OSError):
                production.check_production(self.env)
            storage.assert_not_called()

    def test_storage_failure_closes_client_and_propagates(self):
        @contextmanager
        def database():
            yield Mock()

        store = Mock(bucket="archive-production", prefix="production/")
        store.client.list_objects_v2.side_effect = OSError
        with patch.object(production, "connect_production_catalog",
                          return_value=database()), patch.object(
                              production, "connect_storage", return_value=store):
            with self.assertRaises(OSError):
                production.check_production(self.env)
        store.client.close.assert_called_once_with()
