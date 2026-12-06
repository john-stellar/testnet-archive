"""Compare archive transaction layouts on a disposable PostgreSQL service."""

import hashlib
import json
import os
from pathlib import Path
import time
import unittest
from uuid import uuid4

MIGRATION = (Path(__file__).resolve().parents[1] / "migrations" / "postgresql"
             / "0010-transaction-envelopes-and-results.sql")
RESETS = ("2025-06-18", "2026-08-14")
TABLES = ("transaction_envelopes", "transaction_results")
LAYOUTS = ("heap", "reset", "reset_range")


def scanned_relations(plan):
    names = {plan["Relation Name"]} if "Relation Name" in plan else set()
    for child in plan.get("Plans", []):
        names.update(scanned_relations(child))
    return names


@unittest.skipUnless(os.getenv("ARCHIVE_TEST_MIGRATION_DSN"),
                     "PostgreSQL migration service not configured")
class PartitionEvaluationTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql

        self.db = psycopg.connect(os.environ["ARCHIVE_TEST_MIGRATION_DSN"],
                                  autocommit=True)
        self.addCleanup(self.db.close)
        self.sql = sql
        self.db.execute("SET enable_partition_pruning = on")

    def create_layout(self, layout):
        sql = self.sql
        schema = sql.Identifier("partition_eval_" + uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.addCleanup(self.db.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        ddl = MIGRATION.read_text(encoding="utf-8")
        if layout != "heap":
            # Use the real constraints and indexes, changing only table layout.
            self.assertEqual(ddl.count("\n);\n"), 2)
            ddl = ddl.replace("\n);\n", "\n) PARTITION BY LIST (reset_date);\n")
        self.db.execute(ddl, prepare=False)

        if layout != "heap":
            for table in TABLES:
                for i, reset in enumerate(RESETS):
                    parent = table + "_r" + str(i)
                    suffix = (sql.SQL(" PARTITION BY RANGE (ledger_sequence)")
                              if layout == "reset_range" else sql.SQL(""))
                    self.db.execute(sql.SQL(
                        "CREATE TABLE {} PARTITION OF {} FOR VALUES IN ({}){}"
                    ).format(sql.Identifier(parent), sql.Identifier(table),
                             sql.Literal(reset), suffix))
                    if layout == "reset_range":
                        for j, (low, high) in enumerate(((2, 1002), (1002, 2002))):
                            self.db.execute(sql.SQL(
                                "CREATE TABLE {} PARTITION OF {} FOR VALUES FROM ({}) TO ({})"
                            ).format(sql.Identifier(parent + "_l" + str(j)),
                                     sql.Identifier(parent), sql.Literal(low), sql.Literal(high)))

    def load(self):
        start = time.perf_counter()
        with self.db.transaction():
            self.db.execute("""
                INSERT INTO transaction_envelopes
                SELECT reset_date, ledger, pos,
                       sha256(convert_to(ledger::text || ':' || pos::text, 'UTF8')),
                       decode(repeat('ab', 256), 'hex')
                FROM unnest(ARRAY[%s::date, %s::date]) AS r(reset_date)
                CROSS JOIN generate_series(2, 2001) AS l(ledger)
                CROSS JOIN generate_series(0, 1) AS p(pos)
                """, RESETS)
            self.db.execute("""
                INSERT INTO transaction_results
                SELECT reset_date, ledger_sequence, transaction_index,
                       decode(repeat('cd', 64), 'hex')
                FROM transaction_envelopes
                """)
        elapsed = time.perf_counter() - start
        for table in TABLES:
            self.db.execute(self.sql.SQL("ANALYZE {}").format(self.sql.Identifier(table)))
        return elapsed

    def test_layouts(self):
        import psycopg

        digest = hashlib.sha256(b"500:0").digest()
        queries = {
            "point": ("reset_date = %s AND ledger_sequence = %s", (RESETS[0], 500)),
            "range": ("reset_date = %s AND ledger_sequence >= %s AND ledger_sequence < %s",
                      (RESETS[0], 990, 1002)),
            "boundary": ("reset_date = %s AND ledger_sequence >= %s AND ledger_sequence < %s",
                         (RESETS[0], 1001, 1003)),
            "reset_hash": ("reset_date = %s AND transaction_hash = %s", (RESETS[0], digest)),
            "global_hash": ("transaction_hash = %s", (digest,)),
        }
        # Expected scan fan-out, not a brittle assumption about index/scan type.
        fanout = {
            "heap": (1, 1, 1, 1, 1),
            "reset": (1, 1, 1, 1, 2),
            "reset_range": (1, 1, 2, 2, 4),
        }
        baseline = {}
        for layout in LAYOUTS:
            with self.subTest(layout=layout):
                self.create_layout(layout)
                elapsed = self.load()
                self.assertEqual(self.db.execute(
                    "SELECT count(*) FROM transaction_envelopes JOIN transaction_results "
                    "USING (reset_date, ledger_sequence, transaction_index)"
                ).fetchone(), (8000,))
                size = self.db.execute("""
                    SELECT sum(pg_total_relation_size(c.oid))
                    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = current_schema() AND c.relkind = 'r'
                    """).fetchone()[0]
                metrics = {"layout": layout, "load_seconds": elapsed,
                           "leaf_bytes": int(size), "queries": {}}
                for (name, (predicate, params)), expected in zip(queries.items(), fanout[layout]):
                    statement = ("SELECT reset_date, ledger_sequence, transaction_index "
                                 "FROM transaction_envelopes WHERE " + predicate +
                                 " ORDER BY reset_date, ledger_sequence, transaction_index")
                    rows = self.db.execute(statement, params).fetchall()
                    if layout == "heap":
                        baseline[name] = rows
                    self.assertEqual(rows, baseline[name])
                    self.assertEqual(len(rows), {
                        "point": 2, "range": 24, "boundary": 4,
                        "reset_hash": 1, "global_hash": 2,
                    }[name])
                    report = self.db.execute(
                        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement, params
                    ).fetchone()[0][0]
                    relations = scanned_relations(report["Plan"])
                    self.assertEqual(len(relations), expected, (layout, name, relations))
                    metrics["queries"][name] = {
                        "relations": sorted(relations),
                        "planning_ms": report["Planning Time"],
                        "execution_ms": report["Execution Time"],
                        "shared_hits": report["Plan"].get("Shared Hit Blocks", 0),
                        "shared_reads": report["Plan"].get("Shared Read Blocks", 0),
                    }
                print(json.dumps(metrics, sort_keys=True), flush=True)
                with self.assertRaises(psycopg.errors.UniqueViolation):
                    self.db.execute("INSERT INTO transaction_envelopes "
                                    "SELECT * FROM transaction_envelopes LIMIT 1")
                with self.assertRaises(psycopg.errors.UniqueViolation):
                    self.db.execute(
                        "INSERT INTO transaction_envelopes "
                        "SELECT reset_date, ledger_sequence, 2, transaction_hash, envelope_xdr "
                        "FROM transaction_envelopes WHERE transaction_index = 0 LIMIT 1")
                with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                    self.db.execute("INSERT INTO transaction_results VALUES "
                                    "(%s, 500, 2, decode('00000000', 'hex'))", (RESETS[0],))
                if layout != "heap":
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        self.db.execute("INSERT INTO transaction_envelopes VALUES "
                                        "('2027-01-01', 2, 0, %s, decode('00000000', 'hex'))",
                                        (digest,))
                if layout == "reset_range":
                    with self.assertRaises(psycopg.errors.CheckViolation):
                        self.db.execute("INSERT INTO transaction_envelopes VALUES "
                                        "(%s, 2002, 0, %s, decode('00000000', 'hex'))",
                                        (RESETS[0], digest))


if __name__ == "__main__":
    unittest.main()
