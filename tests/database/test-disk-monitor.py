import contextlib
import importlib.util
import io
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location(
    "database_disk_monitor", ROOT / "tools/database/disk-monitor.py"
)
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


class Cursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class Connection:
    def __init__(self, row):
        self.row = row
        self.statements = []

    @contextlib.contextmanager
    def transaction(self):
        yield self

    def execute(self, statement):
        self.statements.append(statement)
        return Cursor(self.row)


class DatabaseDiskMonitorTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            monitor.DSN_SETTING: (
                "host=db.example dbname=archive user=disk_monitor sslmode=verify-full"
            ),
            monitor.LIMIT_SETTING: "1000",
        }
        self.parsed = {
            "host": "db.example", "dbname": "archive", "user": "disk_monitor",
            "sslmode": "verify-full",
        }
        self.observed_at = datetime(2026, 12, 11, 21, 0, tzinfo=timezone.utc)

    def test_database_dsn_requires_remote_verified_identity(self):
        self.assertEqual(monitor.database_dsn(self.env, parse=lambda _: self.parsed),
                         self.env[monitor.DSN_SETTING])
        invalid = [
            {},
            {**self.parsed, "host": ""},
            {**self.parsed, "host": "/var/run/postgresql"},
            {**self.parsed, "host": "@abstract"},
            {**self.parsed, "dbname": ""},
            {**self.parsed, "user": ""},
            {**self.parsed, "sslmode": "require"},
            {**self.parsed, "service": "archive"},
        ]
        for settings in invalid:
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                monitor.database_dsn(self.env, parse=lambda _: settings)
        with self.assertRaises(ValueError):
            monitor.database_dsn({monitor.DSN_SETTING: "host=db.example\x00"},
                                 parse=lambda _: self.parsed)
        with self.assertRaises(ValueError):
            monitor.database_dsn(self.env, parse=lambda _: (_ for _ in ()).throw(
                RuntimeError("private connection detail")
            ))

    def test_libpq_parser_accepts_verified_dsn_when_installed(self):
        try:
            import psycopg.conninfo  # noqa: F401
        except ImportError:
            self.skipTest("psycopg is not installed in this local test environment")
        self.assertEqual(monitor.database_dsn(self.env), self.env[monitor.DSN_SETTING])

    def test_policy_validation(self):
        self.assertEqual(monitor.policy(self.env), (1000, 80))
        self.assertEqual(monitor.policy({**self.env, monitor.WARNING_SETTING: "95"}),
                         (1000, 95))
        for key, value in ((monitor.LIMIT_SETTING, "0"),
                           (monitor.LIMIT_SETTING, "-1"),
                           (monitor.LIMIT_SETTING, "1.5"),
                           (monitor.LIMIT_SETTING, str(2**63)),
                           (monitor.WARNING_SETTING, "0"),
                           (monitor.WARNING_SETTING, "100"),
                           (monitor.WARNING_SETTING, "NaN")):
            env = dict(self.env)
            env[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                monitor.policy(env)

    def test_threshold_boundaries(self):
        below = monitor.assess("archive", 799, 1000, 80, observed_at=self.observed_at)
        warning = monitor.assess("archive", 800, 1000, 80, observed_at=self.observed_at)
        critical = monitor.assess("archive", 1000, 1000, 80, observed_at=self.observed_at)
        self.assertEqual(below["alerts"], [])
        self.assertEqual(warning["alerts"], [
            {"kind": "database-capacity", "severity": "warning"}
        ])
        self.assertEqual(critical["alerts"], [
            {"kind": "database-capacity", "severity": "critical"}
        ])
        self.assertEqual(critical["remaining_bytes"], 0)
        self.assertEqual(critical["usage_percent"], 100.0)
        self.assertEqual(critical["observed_at_utc"], self.observed_at.isoformat())
        self.assertIn("WAL", critical["scope"])

    def test_measure_uses_bounded_read_only_database_query(self):
        connection = Connection(("archive", 850))
        calls = []

        @contextlib.contextmanager
        def connect(dsn, **kwargs):
            calls.append((dsn, kwargs))
            yield connection

        report = monitor.measure(
            self.env, connect=connect, parse=lambda _: self.parsed,
            now=lambda: self.observed_at,
        )
        self.assertEqual(calls, [(self.env[monitor.DSN_SETTING], {
            "sslmode": "verify-full", "gssencmode": "disable", "connect_timeout": 5,
        })])
        self.assertEqual(connection.statements, [
            "SET TRANSACTION READ ONLY",
            "SET LOCAL statement_timeout = '5s'",
            "SELECT current_database(), pg_database_size(current_database())",
        ])
        self.assertEqual(report["database_bytes"], 850)
        self.assertEqual(report["alerts"][0]["severity"], "warning")

    def test_invalid_size_row_fails_closed(self):
        for row in (("archive", -1), ("archive", True), ("archive", "100"),
                    ("archive",), None):
            connection = Connection(row)

            @contextlib.contextmanager
            def connect(*args, **kwargs):
                yield connection

            with self.subTest(row=row), self.assertRaises(ValueError):
                monitor.measure(self.env, connect=connect, parse=lambda _: self.parsed)

    def test_main_redacts_driver_details(self):
        stderr = io.StringIO()
        stdout = io.StringIO()
        with patch.object(monitor, "measure", side_effect=RuntimeError(
                "postgresql://disk_monitor:private-password@db.example/archive")), \
                contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            result = monitor.main()
        self.assertEqual(result, 2)
        self.assertIn("RuntimeError", stderr.getvalue())
        self.assertNotIn("private-password", stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")

    def test_main_returns_nonzero_for_capacity_alerts(self):
        report = monitor.assess("archive", 900, 1000, 80, observed_at=self.observed_at)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(monitor, "measure", return_value=report), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = monitor.main()
        self.assertEqual(result, 1)
        self.assertIn('"database_bytes": 900', stdout.getvalue())
        self.assertIn('"severity": "warning"', stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
