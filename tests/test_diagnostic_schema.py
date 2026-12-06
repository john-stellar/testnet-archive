"""PostgreSQL integration tests for diagnostic-event storage."""

import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from database_migrations import load_migrations, migrate, MIGRATION_DIRECTORY


class DiagnosticMigrationFilesTest(unittest.TestCase):
    def test_repository_migration(self):
        rows = [row for row in load_migrations() if row.name.endswith("-diagnostic-events.sql")]
        self.assertEqual(len(rows), 1)
        self.assertIn("CREATE TABLE diagnostic_events", rows[0].sql)


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class DiagnosticSchemaTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.connection = psycopg.connect(
            os.environ["ARCHIVE_TEST_MIGRATION_DSN"], autocommit=True)
        self.addCleanup(self.connection.close)
        schema = sql.Identifier("diagnostic_" + uuid4().hex)
        self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.connection.execute,
                        sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.connection.execute(sql.SQL("SET search_path TO {}").format(schema))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        migrations = load_migrations()
        target = next(row for row in migrations if row.name.endswith("-diagnostic-events.sql"))
        for row in migrations[:target.version - 1]:
            (directory / row.name).write_bytes((MIGRATION_DIRECTORY / row.name).read_bytes())
        self.assertEqual(migrate(self.connection, directory),
                         list(range(1, target.version)))
        for row in migrations[target.version - 1:]:
            (directory / row.name).write_bytes((MIGRATION_DIRECTORY / row.name).read_bytes())
        self.assertEqual(migrate(self.connection, directory),
                         list(range(target.version, len(migrations) + 1)))
        self.assertEqual(migrate(self.connection, directory), [])

    @staticmethod
    def payload(success=False, event_type=2, contract=None):
        # DiagnosticEvent: XDR bool followed by ContractEvent v0, optional
        # contract ID, event type, body v0, zero topics, and SCV_VOID (1).
        return (struct.pack(">III", int(success), 0, int(contract is not None))
                + (contract or b"")
                + struct.pack(">IIII", event_type, 0, 0, 1))

    def insert(self, **overrides):
        values = dict(reset_date="2024-01-01", ledger_sequence=4294967295,
                      transaction_index=0, diagnostic_index=0,
                      transaction_hash=b"t" * 32, in_successful_contract_call=False,
                      event_type=2, contract_id=None,
                      diagnostic_xdr=self.payload())
        values.update(overrides)
        self.connection.execute(
            "INSERT INTO diagnostic_events (reset_date, ledger_sequence, "
            "transaction_index, diagnostic_index, transaction_hash, "
            "in_successful_contract_call, event_type, contract_id, diagnostic_xdr) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", tuple(values.values()))

    def test_exact_bytes_order_failed_calls_and_reset_isolation(self):
        contract = b"c" * 32
        payload = self.payload(True, 1, contract)
        self.insert()
        self.insert(diagnostic_index=1, in_successful_contract_call=True,
                    event_type=1, contract_id=contract, diagnostic_xdr=payload)
        self.insert(reset_date="2024-02-01")
        self.insert(transaction_index=1)
        rows = self.connection.execute(
            "SELECT diagnostic_index, in_successful_contract_call, event_type, "
            "contract_id, diagnostic_xdr FROM diagnostic_events "
            "WHERE reset_date = '2024-01-01' AND transaction_index = 0 "
            "ORDER BY diagnostic_index").fetchall()
        self.assertEqual(rows, [(0, False, 2, None, self.payload()),
                                (1, True, 1, contract, payload)])
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM diagnostic_events WHERE transaction_hash = %s",
            (b"t" * 32,)).fetchone(), (4,))
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM diagnostic_events WHERE contract_id = %s",
            (contract,)).fetchone(), (1,))

    def test_reject_invalid_identity_metadata_and_payload_shape(self):
        import psycopg
        self.insert()
        for overrides in (
            {},
            {"diagnostic_index": -1},
            {"diagnostic_index": 4294967296},
            {"transaction_index": 4294967296},
            {"ledger_sequence": 1},
            {"ledger_sequence": 4294967296},
            {"reset_date": "infinity"},
            {"diagnostic_index": 1, "transaction_hash": b"short"},
            {"diagnostic_index": 1, "contract_id": b"short"},
            {"diagnostic_index": 1, "event_type": -1},
            {"diagnostic_index": 1, "diagnostic_xdr": b""},
            {"diagnostic_index": 1, "diagnostic_xdr": self.payload() + b"x"},
            {"diagnostic_index": 1, "in_successful_contract_call": True},
            {"diagnostic_index": 1, "diagnostic_xdr": b"\x00\x00\x00\x02" + self.payload()[4:]},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(psycopg.IntegrityError):
                    self.insert(**overrides)
        self.assertEqual(self.connection.execute(
            "SELECT count(*) FROM diagnostic_events").fetchone(), (1,))
