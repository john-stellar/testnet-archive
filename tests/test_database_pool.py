"""Connection-pool configuration and live PostgreSQL service regressions."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_pool import PoolSettings, configure_utc, connect_utc, open_database_pool, PREFIX


class PoolConfigTest(unittest.TestCase):
    def test_defaults_and_overrides(self):
        self.assertEqual(PoolSettings.from_environment({}),
                         PoolSettings(1, 4, 5, 16, 300, 1800))
        env = {PREFIX + "MIN_SIZE": "2", PREFIX + "MAX_SIZE": "8",
               PREFIX + "TIMEOUT_SECONDS": "9", PREFIX + "MAX_WAITING": "20",
               PREFIX + "MAX_IDLE_SECONDS": "30",
               PREFIX + "MAX_LIFETIME_SECONDS": "120"}
        self.assertEqual(PoolSettings.from_environment(env),
                         PoolSettings(2, 8, 9, 20, 30, 120))

    def test_invalid_config_fails_before_connecting(self):
        for env in ({PREFIX + "MIN_SIZE": "5"},
                    {PREFIX + "MAX_SIZE": "0"},
                    {PREFIX + "MAX_WAITING": "0"},
                    {PREFIX + "TIMEOUT_SECONDS": "nan"},
                    {PREFIX + "MAX_IDLE_SECONDS": "-1"},
                    {PREFIX + "MAX_LIFETIME_SECONDS": "999999"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                with open_database_pool("synthetic", environ=env):
                    self.fail("unexpected connection")
        with self.assertRaises(ValueError):
            with open_database_pool("", environ={}):
                self.fail("unexpected connection")

    def test_direct_connection_configures_utc(self):
        module = Mock()
        context = module.connect.return_value
        connection = context.__enter__ = Mock(return_value=Mock())
        context.__exit__ = Mock(return_value=False)
        db = connection.return_value
        transaction = db.transaction.return_value
        transaction.__enter__ = Mock()
        transaction.__exit__ = Mock(return_value=False)
        with patch.dict(sys.modules, {"psycopg": module}):
            with connect_utc("synthetic", autocommit=True) as actual:
                self.assertIs(actual, db)
                db.execute.assert_called_once_with("SET TIME ZONE 'UTC'")
            module.connect.assert_called_once_with("synthetic", autocommit=True)
            transaction.__exit__.assert_called_once_with(None, None, None)

    def test_lifecycle_and_startup_failure(self):
        module = Mock()
        pool = module.ConnectionPool.return_value
        with patch.dict(sys.modules, {"psycopg_pool": module}):
            with open_database_pool("synthetic", environ={}) as actual:
                self.assertIs(actual, pool)
            module.ConnectionPool.assert_called_once_with(
                conninfo="synthetic", min_size=1, max_size=4, timeout=5,
                max_waiting=16, max_idle=300, max_lifetime=1800,
                kwargs={"connect_timeout": 5},
                configure=configure_utc, reset=configure_utc,
                check=module.ConnectionPool.check_connection, open=False)
            pool.open.assert_called_once_with(wait=True, timeout=5)
            pool.close.assert_called_once()
            pool.reset_mock()
            pool.open.side_effect = RuntimeError("startup failed")
            with self.assertRaises(RuntimeError):
                with open_database_pool("synthetic", environ={}):
                    self.fail("unexpected lease")
            pool.close.assert_called_once()


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_POOL_DSN"),
                     "PostgreSQL pool integration service not configured")
class PostgresPoolTest(unittest.TestCase):
    def test_utc_direct_and_pooled_connections(self):
        from psycopg.conninfo import make_conninfo
        from psycopg.pq import TransactionStatus
        dsn = make_conninfo(os.environ["ARCHIVE_TEST_POOL_DSN"],
                            options="-c timezone=America/New_York")
        expected = datetime(2025, 11, 2, 6, 30, 0, 123456, tzinfo=timezone.utc)
        original = datetime(2025, 11, 2, 1, 30, 0, 123456,
                            tzinfo=timezone(timedelta(hours=-5)))

        def check(connection):
            self.assertEqual(connection.info.transaction_status, TransactionStatus.IDLE)
            self.assertEqual(connection.execute("SHOW TimeZone").fetchone()[0], "UTC")
            connection.execute("CREATE TEMP TABLE utc_probe (stamp TIMESTAMPTZ)")
            connection.execute("INSERT INTO utc_probe VALUES (%s)", (original,))
            stamp, rendered = connection.execute(
                "SELECT stamp, stamp::text FROM utc_probe").fetchone()
            self.assertEqual(stamp, expected)
            self.assertEqual(stamp.utcoffset(), timedelta(0))
            self.assertEqual(rendered, "2025-11-02 06:30:00.123456+00")
            connection.execute("DROP TABLE utc_probe")

        for autocommit in (False, True):
            with self.subTest(autocommit=autocommit):
                with connect_utc(dsn, autocommit=autocommit) as connection:
                    check(connection)
        with open_database_pool(dsn, environ={PREFIX + "MAX_SIZE": "1"}) as pool:
            with pool.connection() as connection:
                check(connection)
                connection.execute("SET TIME ZONE 'Asia/Tokyo'")
            with pool.connection() as connection:
                self.assertEqual(connection.execute("SHOW TimeZone").fetchone()[0], "UTC")

    def test_reuse_bound_and_recovery(self):
        from psycopg_pool import PoolTimeout
        env = {PREFIX + "MAX_SIZE": "1"}
        with open_database_pool(os.environ["ARCHIVE_TEST_POOL_DSN"],
                                environ=env) as pool:
            with pool.connection() as connection:
                pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
                with self.assertRaises(PoolTimeout):
                    with pool.connection(timeout=0.2):
                        self.fail("pool exceeded maximum")
                connection.execute("CREATE TEMP TABLE pool_probe (n INTEGER)")
                connection.execute("INSERT INTO pool_probe VALUES (1)")
            with self.assertRaises(RuntimeError):
                with pool.connection() as connection:
                    self.assertEqual(connection.execute("SELECT pg_backend_pid()").fetchone()[0], pid)
                    connection.execute("INSERT INTO pool_probe VALUES (2)")
                    raise RuntimeError("rollback")
            with pool.connection() as connection:
                self.assertEqual(connection.execute("SELECT n FROM pool_probe").fetchall(), [(1,)])
                connection.execute("DROP TABLE pool_probe")
        self.assertTrue(pool.closed)

    def test_broken_connection_is_replaced(self):
        env = {PREFIX + "MAX_SIZE": "1"}
        with open_database_pool(os.environ["ARCHIVE_TEST_POOL_DSN"],
                                environ=env) as pool:
            with pool.connection() as connection:
                pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
            # Terminate the idle backend using a separate connection.
            import psycopg
            with psycopg.connect(os.environ["ARCHIVE_TEST_POOL_DSN"]) as other:
                self.assertTrue(other.execute("SELECT pg_terminate_backend(%s)", (pid,)).fetchone()[0])
            with pool.connection() as replacement:
                self.assertNotEqual(replacement.execute("SELECT pg_backend_pid()").fetchone()[0], pid)


if __name__ == "__main__":
    unittest.main()
