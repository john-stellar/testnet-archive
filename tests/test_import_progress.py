"""Verify the authenticated progress display and invalid snapshot handling."""
import json
from pathlib import Path
import tempfile
import unittest

from test_admin_auth import DIGEST, TOKEN, admin_auth, request
from import_progress import Progress, read_progress


class ProgressPageTest(unittest.TestCase):
    def test_authenticated_snapshot_and_unknown_remaining(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "progress.json"
            writer = Progress(path)
            writer.publish("processing", listed=10, downloaded=3, reused=2, failed=1,
                           unlisted_resets=1, reset="2026-08-14")
            app = admin_auth.create_app({
                admin_auth.DIGEST_ENV: DIGEST, admin_auth.ACCOUNTS_ENV: "administrator",
                admin_auth.AUDIT_ENV: Path(folder) / "audit.sqlite3",
                "TESTNET_ARCHIVE_IMPORT_PROGRESS": path,
            })

            def page(**kwargs):
                return request(app, **{"PATH_INFO": "/admin/imports",
                                       "HTTP_AUTHORIZATION": "Bearer " + TOKEN, **kwargs})

            before = path.read_bytes()
            body = page()["body"].decode()
            self.assertIn("Remaining listed batches: 5 (4 not yet attempted; 1 require retry or inspection)", body)
            self.assertIn("1 reset(s) still to list", body)
            self.assertNotIn("<progress ", body)
            self.assertNotIn(str(path), body)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(page(HTTP_AUTHORIZATION="")["status"], "401 Unauthorized")
            writer.publish("finished", listed=10, downloaded=5, reused=3, failed=2,
                           unlisted_resets=0)
            body = page()["body"].decode()
            self.assertIn('value="8" max="10"', body)
            self.assertIn("Remaining listed batches: 2", body)
            writer.interrupt()
            self.assertEqual(read_progress(path)["phase"], "interrupted")
            self.assertEqual(read_progress(path)["failed"], 2)
            invalid = json.loads(path.read_text())
            invalid["downloaded"] = 99
            path.write_text(json.dumps(invalid))
            self.assertIn(b"remaining work is unknown", page()["body"])
            path.unlink()
            self.assertIn(b"remaining work is unknown", page()["body"])
