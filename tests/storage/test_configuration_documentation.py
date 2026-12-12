"""Keep the operator storage configuration example aligned with the factory."""

from pathlib import Path
import re
import shlex
import unittest

from tools.storage_environment import storage_settings


ROOT = Path(__file__).resolve().parents[2]


class StorageConfigurationDocumentationTest(unittest.TestCase):
    def test_staging_example_is_valid_without_network(self):
        document = (ROOT / "research/storage/configuration.md").read_text(encoding="utf-8")
        block = re.search(r"```sh\n((?:export [^\n]+\n)+)```", document)
        self.assertIsNotNone(block)
        env = dict(shlex.split(line)[1].split("=", 1)
                   for line in block.group(1).splitlines())
        bucket, settings = storage_settings(env)
        self.assertEqual(bucket, "archive-staging")
        self.assertEqual(settings, {
            "endpoint_url": "https://s3.example.test",
            "region_name": "us-east-1",
            "prefix": "staging",
            "addressing_style": "path",
        })

    def test_runbook_is_discoverable_and_links_resolve(self):
        path = ROOT / "research/storage/configuration.md"
        deployment = (ROOT / "deploy/README.md").read_text(encoding="utf-8")
        self.assertIn("../research/storage/configuration.md", deployment)
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            with self.subTest(target=target):
                self.assertTrue((path.parent / target).is_file())
