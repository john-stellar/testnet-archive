import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile


SCRIPT = Path(__file__).resolve().parents[2] / "tools/development/infrastructure-backup.py"
SPEC = importlib.util.spec_from_file_location("infrastructure_backup", SCRIPT)
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)


class InfrastructureBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        self.output = Path(self.temp.name) / "backup.zip"
        self.git("init", "-q")
        self.git("config", "user.name", "Backup test")
        self.git("config", "user.email", "backup@example.invalid")
        for name in backup.CONFIG_PATHS:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name + "\n", encoding="utf-8")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args])

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "Fixture")
        return self.git("rev-parse", "HEAD").decode().strip()

    def test_pinned_revision_and_exact_allowlist(self):
        first = self.git("rev-parse", "HEAD").decode().strip()
        (self.repo / "vercel.json").write_text("new committed config")
        (self.repo / "deploy/private.env").write_text("synthetic tracked secret")
        self.commit()
        (self.repo / "vercel.json").write_text("uncommitted config")
        (self.repo / ".env").write_text("synthetic untracked secret")
        manifest = backup.snapshot(self.repo, first, self.output)
        self.assertEqual(manifest["commit"], first)
        self.assertEqual(backup.verify(self.output), manifest)
        with zipfile.ZipFile(self.output) as archive:
            self.assertEqual(set(archive.namelist()), set(backup.CONFIG_PATHS) | {backup.MANIFEST})
            self.assertEqual(archive.read("vercel.json"), b"vercel.json\n")

    def test_no_replacement(self):
        backup.snapshot(self.repo, "HEAD", self.output)
        before = self.output.read_bytes()
        with self.assertRaises(FileExistsError):
            backup.snapshot(self.repo, "HEAD", self.output)
        self.assertEqual(self.output.read_bytes(), before)

    def test_missing_or_symlink_configuration_fails_closed(self):
        path = self.repo / "vercel.json"
        path.unlink()
        self.commit()
        with self.assertRaises(ValueError):
            backup.snapshot(self.repo, "HEAD", self.output)
        path.symlink_to("outside")
        self.commit()
        with self.assertRaises(ValueError):
            backup.snapshot(self.repo, "HEAD", self.output)
        self.assertFalse(self.output.exists())

    def test_changed_content_rejected(self):
        backup.snapshot(self.repo, "HEAD", self.output)
        with zipfile.ZipFile(self.output) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        entries["vercel.json"] = b"changed"
        with zipfile.ZipFile(self.output, "w") as archive:
            for name, data in entries.items():
                archive.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            backup.verify(self.output)


if __name__ == "__main__":
    unittest.main()
