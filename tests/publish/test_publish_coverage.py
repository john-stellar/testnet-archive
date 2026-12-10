"""Coverage exports include only sequence-checked archive data."""
import json
import runpy
import tempfile
import unittest
from pathlib import Path

from tests.ledger.test_ledger_sequences import batch, backref

build_coverage = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "tools" / "publish/publish-coverage.py")
)["build_coverage"]


class PublishCoverageTest(unittest.TestCase):
    def save(self, root, name, reset, first, last, sequences):
        artifact = root / (name + ".xdr.zst")
        artifact.write_bytes(batch(first, last, sequences))
        manifest = backref.make_manifest(artifact, reset, "s3://example/" + artifact.name,
                                         first, last)
        (root / (artifact.name + ".backref.json")).write_text(json.dumps(manifest))

    def test_empty_archive_is_explicit(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(build_coverage(root), {
                "schema": "stellar-testnet-archive-coverage-v1", "resets": []
            })

    def test_coverage_is_reset_specific_and_excludes_local_metadata(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            self.save(root, "a", "2026-08-14", 4, 6, [4, 5, 6])
            self.save(root, "b", "2026-08-14", 6, 7, [6, 7])
            self.save(root, "c", "2026-08-14", 10, 10, [10])
            self.save(root, "d", "2026-05-01", 2, 2, [2])
            self.assertEqual(build_coverage(root)["resets"], [
                {"reset_date": "2026-05-01", "ranges": [[2, 2]]},
                {"reset_date": "2026-08-14", "ranges": [[4, 7], [10, 10]]},
            ])

    def test_invalid_batch_prevents_publication(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            self.save(root, "valid", "2026-08-14", 2, 2, [2])
            self.save(root, "invalid", "2026-08-14", 4, 5, [4, 4])
            with self.assertRaisesRegex(ValueError, "audit failed"):
                build_coverage(root)
