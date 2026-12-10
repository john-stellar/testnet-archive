"""Check the protected dashboard's range controls and exact script policy."""
import base64
import hashlib
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.admin.test_admin_auth import DIGEST, TOKEN, admin_auth, request
import admin_imports


class ImportRangeSelectionTests(unittest.TestCase):
    def page(self, summary, **overrides):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = admin_auth.create_app({
            admin_auth.DIGEST_ENV: DIGEST,
            admin_auth.ACCOUNTS_ENV: "administrator",
            admin_auth.AUDIT_ENV: Path(folder.name) / "audit.sqlite3",
            "TESTNET_ARCHIVE_SOURCE_INVENTORY_DATABASE": "unused-test-path",
        })
        with patch.object(admin_imports, "inventory_summary", return_value=summary):
            return request(app, **{
                "PATH_INFO": "/admin/imports",
                "HTTP_AUTHORIZATION": "Bearer " + TOKEN,
                **overrides,
            })

    def test_range_controls_and_script_hash(self):
        page = self.page(("2026-01-01T00:00:00Z", [
            ("2025-06-18", 2, 1000, 2, 30),
            ("2025-12-18", 1, 2000, 10, 100),
            ("<script>", 1, 5, 2, 3),
        ], {"2025-06-18": [(2, 30)], "2025-12-18": [(10, 100)]}))
        self.assertEqual(page["status"], "200 OK")
        body = page["body"].decode()
        self.assertIn('value="2025-06-18" data-first="2" data-last="30"', body)
        self.assertIn('value="2025-12-18" data-first="10" data-last="100"', body)
        self.assertNotIn('value="&lt;script&gt;"', body)
        self.assertIn('id="range-draft" readonly', body)
        self.assertIn("Pre-import confirmation summary", body)
        self.assertIn('id="range-confirmation"', body)
        self.assertIn("Import execution is not enabled", body)
        self.assertIn("may contain gaps", body)
        script = re.search(r'<script type="text/javascript">(.*?)</script>', body, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        csp = page["headers"]["Content-Security-Policy"]
        self.assertIn("script-src 'sha256-" + digest + "'", csp)
        self.assertIn("form-action 'none'", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_no_selection_without_current_inventory_or_authorization(self):
        for summary in (None, ("2026-01-01T00:00:00Z", [], {})):
            self.assertNotIn(b'id="range-add"', self.page(summary)["body"])
        page = self.page(("2026-01-01T00:00:00Z", [], {}), HTTP_AUTHORIZATION="")
        self.assertEqual(page["status"], "401 Unauthorized")
        self.assertNotIn(b'id="range-add"', page["body"])
