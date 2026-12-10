"""Run optional independent evidence checks on a private staged batch."""

import importlib.util
from pathlib import Path

import testnet_backref as backref
from verify_checkpoint import verify_checkpoint


def _load_pins(path, digest):
    # The existing catalog verifier is also a standalone hyphenated CLI.
    spec = importlib.util.spec_from_file_location(
        "archive_pins", (Path(__file__).resolve().parents[0] / "archive/archive-pins.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load_pins(path, digest)


def verify_available(artifact, manifest, metadata, relative_key, max_decoded_bytes,
                     *, pin_catalog=None, pin_catalog_sha256=None, checkpoint=None):
    """Check only independently supplied evidence for the exact batch.

    Unavailable evidence is not a successful verification. Invalid evidence
    or a mismatch raises before any ingestion transaction is committed.
    The caller owns immutable staging and validates the Galexie object identity.
    """
    reset = metadata["reset_date"]
    first, last = (metadata["ledger_range"][key] for key in ("first", "last"))
    report = {
        "independent_digest": {"status": "unavailable", "reason": "no catalog supplied"},
        "checkpoint": {"status": "unavailable", "reason": "no checkpoint supplied"},
    }
    if (pin_catalog is None) != (pin_catalog_sha256 is None):
        raise ValueError("Supply both independent pin catalog arguments")
    if pin_catalog is not None:
        catalog_digest = backref.validate_digest(pin_catalog_sha256)
        pins = _load_pins(pin_catalog, catalog_digest)
        pin = pins.get((reset, relative_key))
        if pin is None:
            report["independent_digest"] = {
                "status": "unavailable", "reason": "no pin for this reset and object",
                "catalog_sha256": catalog_digest}
        else:
            backref.verify(artifact, manifest, *pin)
            report["independent_digest"] = {
                "status": "pinned-byte-match", "catalog_sha256": catalog_digest,
                "artifact_sha256": pin[0], "manifest_sha256": pin[1]}
    if checkpoint is not None:
        anchor_reset, sequence, digest = checkpoint
        backref.validate_reset_date(anchor_reset)
        backref.validate_bounds(sequence, sequence)
        digest = backref.validate_digest(digest)
        if anchor_reset != reset or not first <= sequence <= last:
            report["checkpoint"] = {
                "status": "unavailable", "reason": "checkpoint outside this reset or batch"}
        else:
            result = verify_checkpoint([manifest], reset, first, sequence, digest,
                                       max_decoded_bytes)
            report["checkpoint"] = {"status": "anchored-headers", **result}
    return report
