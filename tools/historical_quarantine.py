"""Private, immutable evidence for rejected historical ingestion batches."""

from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

import testnet_archive as archive
import testnet_backref as backref


class ConflictingHistoricalRecord(ValueError):
    """A batch or ledger disagrees with already committed history."""


def retain_rejected(parent, artifact, manifest, reason):
    """Retain the exact staged bytes, without exposing a canonical manifest."""
    root = archive.safe_directory(parent, (".ledger-quarantine",))
    artifact_size, artifact_digest = backref.fingerprint(artifact)
    manifest_size, manifest_digest = backref.fingerprint(manifest)
    evidence = {
        "schema": "stellar-testnet-rejected-batch-v1",
        "reason": reason,
        "artifact_name": artifact.name,
        "artifact_sha256": artifact_digest,
        "artifact_size_bytes": artifact_size,
        "manifest_sha256": manifest_digest,
        "manifest_size_bytes": manifest_size,
    }
    raw = (json.dumps(evidence, sort_keys=True, indent=2) + "\n").encode("utf-8")
    target = root / hashlib.sha256(raw).hexdigest()

    def verify_existing():
        if target.is_symlink() or not target.is_dir():
            raise ValueError("unsafe historical quarantine directory")
        payload, metadata, report = (target / name for name in
                                     ("artifact.bin", "manifest.bin", "rejection.json"))
        if any(path.is_symlink() or not path.is_file()
               for path in (payload, metadata, report)):
            raise ValueError("unsafe historical quarantine evidence")
        if (report.stat().st_size != len(raw) or report.read_bytes() != raw
                or backref.fingerprint(payload) != (artifact_size, artifact_digest)
                or backref.fingerprint(metadata) != (manifest_size, manifest_digest)):
            raise ValueError("historical quarantine evidence differs from rejection")

    if not os.path.lexists(target):
        with tempfile.TemporaryDirectory(prefix=".partial-", dir=root) as directory:
            stage = Path(directory) / "evidence"
            stage.mkdir(mode=0o700)
            for source, name in ((artifact, "artifact.bin"), (manifest, "manifest.bin")):
                with source.open("rb") as incoming, (stage / name).open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                    archive.sync_file(outgoing)
            with (stage / "rejection.json").open("xb") as outgoing:
                outgoing.write(raw)
                archive.sync_file(outgoing)
            archive.sync_directory(stage)
            try:
                stage.rename(target)
            except OSError as exc:
                # A concurrent writer may have published the same evidence.
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
    verify_existing()
    archive.sync_directory(root)
    archive.sync_directory(root.parent)
    return target


@contextmanager
def quarantine_rejected(parent, artifact, manifest):
    """Record deterministic data rejection only, after any transaction rolls back."""
    try:
        yield
    except ValueError as exc:
        # Missing dependencies or an operator's decoding budget do not establish
        # that the historical record itself is malformed.
        if isinstance(exc.__cause__, ImportError) or str(exc) == "decoded data exceeds limit":
            raise
        reason = ("conflict" if isinstance(exc, ConflictingHistoricalRecord)
                  else "malformed")
        retain_rejected(parent, artifact, manifest, reason)
        raise
