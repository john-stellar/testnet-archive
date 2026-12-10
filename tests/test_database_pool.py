"""Connection-pool configuration and live PostgreSQL service regressions."""

from datetime import datetime, timedelta, timezone
import os
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_pool import (PoolSettings, configure_public_session, connect_utc,
                           connect_public, connect_public_sqlite, open_database_pool,
                           query_timeout_ms, PREFIX)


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

    def test_query_timeout_validation(self):
        name = "TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS"
        self.assertEqual(query_timeout_ms({}), 5000)
        self.assertEqual(query_timeout_ms({name: "25"}), 25)
        for value in ("0", "-1", "60001", "nan", "1.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                query_timeout_ms({name: value})

    def test_direct_public_connection_sets_timeout(self):
        from unittest.mock import MagicMock
        module = MagicMock()
        db = module.connect.return_value.__enter__.return_value
        with patch.dict(sys.modules, {"psycopg": module}):
            with connect_public("synthetic", environ={
                "TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS": "250"
            }) as actual:
                self.assertIs(actual, db)
            module.connect.assert_called_once_with("synthetic", connect_timeout=5)
            db.execute.assert_any_call("SELECT set_config('statement_timeout', %s, false)",
                                       ("250ms",))

    def test_sqlite_interrupts_expired_snapshot(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE probe (n INTEGER)")
                db.executemany("INSERT INTO probe VALUES (?)", [(i,) for i in range(2000)])
            uri = path.as_uri() + "?mode=ro"
            with patch("database_pool.monotonic", side_effect=[0, 1]):
                with connect_public_sqlite(uri, environ={
                    "TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS": "1"
                }) as db:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "interrupted"):
                        db.execute("SELECT sum(n) FROM probe").fetchone()
            with connect_public_sqlite(uri, environ={}) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM probe").fetchone()[0], 2000)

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
                configure=module.ConnectionPool.call_args.kwargs['configure'],
                reset=module.ConnectionPool.call_args.kwargs['configure'],
                check=module.ConnectionPool.check_connection, open=False)
            callback = module.ConnectionPool.call_args.kwargs['configure']
            self.assertIs(callback.func, configure_public_session)
            self.assertEqual(callback.keywords, {'timeout_ms': 5000})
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

    def test_statement_timeout_and_recovery(self):
        from psycopg.errors import QueryCanceled
        dsn = os.environ["ARCHIVE_TEST_POOL_DSN"]
        env = {PREFIX + "MAX_SIZE": "1", "TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS": "100"}
        with connect_public(dsn, environ=env) as connection:
            self.assertEqual(connection.execute("SHOW statement_timeout").fetchone()[0], "100ms")
            connection.rollback()
            with self.assertRaises(QueryCanceled):
                with connection.transaction():
                    connection.execute("SELECT pg_sleep(0.5)")
            self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
        with open_database_pool(dsn, environ=env) as pool:
            with self.assertRaises(QueryCanceled):
                with pool.connection() as connection:
                    connection.execute("SELECT pg_sleep(0.5)")
            with pool.connection() as connection:
                self.assertEqual(connection.execute("SELECT 1").fetchone()[0], 1)
                connection.execute("SET statement_timeout = 0")
            with pool.connection() as connection:
                self.assertEqual(connection.execute("SHOW statement_timeout").fetchone()[0], "100ms")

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
