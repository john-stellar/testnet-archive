"""HTTP regressions for reset-qualified archival provenance and verification."""
from contextlib import closing
from datetime import date, datetime, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
from threading import Thread
import unittest
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import public_evidence_api as evidence

spec = importlib.util.spec_from_file_location("inventory_evidence", ROOT / "tools" / "source-inventory-api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

RESET = "2025-06-18"
OTHER = "2025-08-14"
DIGEST = "a" * 64


class FakeCursor:
    description = None

    def __init__(self):
        self.rows = []

    def execute(self, statement, params):
        self.statement, self.params = statement, params
        if "archive_object_provenance" in statement:
            names = ["manifest_sha256", "archive_key", "artifact_sha256", "reset_date",
                     "relative_key", "first_ledger", "last_ledger", "size_bytes",
                     "compression", "network_id", "source_uri", "captured_at",
                     "manifest_schema", "verification_scope", "recorded_at"]
            self.rows = [
                ("b" * 64, RESET + "/x", DIGEST, date(2025, 6, 18), "x",
                 2, 3, 42, "zstd", "c" * 64, "https://example.org/object",
                 datetime(2025, 6, 19, tzinfo=timezone.utc),
                 "stellar-testnet-backref-v1", "local byte integrity only; NOT consensus authenticity",
                 datetime(2025, 6, 19, tzinfo=timezone.utc)),
                ("d" * 64, OTHER + "/x", DIGEST, date(2025, 8, 14), "x",
                 2, 3, 42, "zstd", "c" * 64, "https://example.org/other",
                 datetime(2025, 8, 15, tzinfo=timezone.utc),
                 "stellar-testnet-backref-v1", "local byte integrity only; NOT consensus authenticity",
                 datetime(2025, 8, 15, tzinfo=timezone.utc)),
            ]
        else:
            names = ["id", "archive_key", "artifact_sha256", "reset_date",
                     "relative_key", "first_ledger", "last_ledger", "check_kind",
                     "outcome", "checked_at", "verifier_version", "current_coverage"]
            self.rows = [
                (1, RESET + "/x", DIGEST, date(2025, 6, 18), "x", 2, 3,
                 "ledger_sequences", "passed",
                 datetime(2025, 6, 19, tzinfo=timezone.utc), "test-v1", False),
                (2, RESET + "/x", DIGEST, date(2025, 6, 18), "x", 2, 3,
                 "ledger_sequences", "failed",
                 datetime(2025, 6, 20, tzinfo=timezone.utc), "test-v1", False),
            ]
        if "o.reset_date = %s" in statement:
            self.rows = [row for row in self.rows if row[3].isoformat() == params[0]]
        if "p.manifest_sha256 > %s" in statement:
            self.rows = [row for row in self.rows if row[0] > params[-2]]
        if "v.id > %s" in statement:
            self.rows = [row for row in self.rows if row[0] > params[-2]]
        self.description = [type("Column", (), {"name": name}) for name in names]
        self.rows = self.rows[:params[-1]]

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeConnection:
    def __init__(self):
        self.statements = []
        self.last_cursor = None
        self.rolled_back = False

    def execute(self, statement):
        self.statements.append(statement)

    def cursor(self):
        self.last_cursor = FakeCursor()
        return self.last_cursor

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class EvidenceAPITest(unittest.TestCase):
    def setUp(self):
        self.connections = []
        def database(*args, **kwargs):
            connection = FakeConnection()
            self.connections.append(connection)
            return connection
        self.database = database
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), api.handler(Path("/nonexistent/catalog"), evidence_dsn="test")
        )
        self.port = server.server_port
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        # Use a fake database connection at the API module boundary.
        self.original = api.read_evidence
        api.read_evidence = lambda dsn, path, query: evidence.read_endpoint(
            dsn, path, query, connect=self.database
        )
        self.addCleanup(setattr, api, "read_evidence", self.original)

    def request(self, path, method="GET"):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request(method, path)
            response = conn.getresponse()
            body = response.read()
            return response.status, json.loads(body) if body else None, dict(response.getheaders())

    def test_provenance_cursor_and_reset_identity(self):
        status, body, headers = self.request(evidence.PROVENANCE_ROUTE + "?limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(body["observations"][0]["reset_date"], RESET)
        self.assertEqual(body["observations"][0]["manifest_sha256"], "b" * 64)
        self.assertIsNotNone(body["next_cursor"])
        self.assertIn("REPEATABLE READ READ ONLY", self.connections[0].statements[0])
        self.assertTrue(self.connections[0].rolled_back)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("detail", body["observations"][0])
        query = urlencode({"limit": 1, "cursor": body["next_cursor"]})
        status, next_page, _ = self.request(evidence.PROVENANCE_ROUTE + "?" + query)
        self.assertEqual(status, 200)
        self.assertEqual(next_page["observations"][0]["manifest_sha256"], "d" * 64)
        self.assertIsNone(next_page["next_cursor"])
        self.assertEqual(self.request(evidence.PROVENANCE_ROUTE + "?reset=" + RESET +
                                      "&cursor=" + body["next_cursor"])[0], 400)
        status, filtered, _ = self.request(evidence.PROVENANCE_ROUTE + "?reset=" + RESET)
        self.assertEqual(status, 200)
        self.assertIn(RESET, self.connections[-1].last_cursor.params)
        self.assertEqual(len(filtered["observations"]), 1)

    def test_provenance_source_uris_do_not_disclose_credentials(self):
        self.assertEqual(
            evidence.public_source_uri("s3://aws-public-blockchain/ledger.xdr.zst"),
            "s3://aws-public-blockchain/ledger.xdr.zst"
        )
        self.assertIsNone(evidence.public_source_uri(
            "https://user:secret@example.org/object"
        ))
        self.assertIsNone(evidence.public_source_uri(
            "https://example.org/object?X-Amz-Signature=secret"
        ))
        self.assertIsNone(evidence.public_source_uri(
            "https://example.org/object#credential"
        ))
        self.assertIsNone(evidence.public_source_uri("file:///etc/passwd"))
        self.assertIsNone(evidence.public_source_uri("https://[bad"))

    def test_verification_states_and_cursor(self):
        status, body, _ = self.request(evidence.VERIFICATIONS_ROUTE + "?limit=1&check_kind=ledger_sequences")
        self.assertEqual(status, 200)
        self.assertEqual(body["observations"][0]["outcome"], "passed")
        self.assertFalse(body["observations"][0]["current_coverage"])
        self.assertIn("c.verification_id = v.id", self.connections[-1].last_cursor.statement)
        self.assertIn("NOT EXISTS", self.connections[-1].last_cursor.statement)
        status, following, _ = self.request(evidence.VERIFICATIONS_ROUTE + "?" + urlencode({
            "limit": 1, "check_kind": "ledger_sequences", "cursor": body["next_cursor"]
        }))
        self.assertEqual(status, 200)
        self.assertEqual(following["observations"][0]["outcome"], "failed")
        self.assertFalse(following["observations"][0]["current_coverage"])

    def test_validation_and_read_only_contract(self):
        for query in ["?reset=2025-02-30", "?artifact_sha256=FF",
                      "?artifact_sha256=" + DIGEST.upper(),
                      "?check_kind=unknown", "?outcome=unknown",
                      "?reset=" + RESET + "&reset=" + OTHER,
                      "?limit=0", "?limit=501", "?cursor=broken"]:
            self.assertEqual(self.request(evidence.VERIFICATIONS_ROUTE + query)[0], 400)
        self.assertEqual(self.request(evidence.PROVENANCE_ROUTE + "?check_kind=byte_integrity")[0], 400)
        self.assertEqual(self.request(evidence.PROVENANCE_ROUTE, "HEAD")[:2], (200, None))
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            status, _, headers = self.request(evidence.PROVENANCE_ROUTE, method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        self.assertEqual(self.request("/api/v1/provenance/bad")[0], 404)
        self.assertEqual(evidence.read_endpoint(None, evidence.PROVENANCE_ROUTE)[0], 503)


if __name__ == "__main__":
    unittest.main()
