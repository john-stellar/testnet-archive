#!/usr/bin/env python3
"""Poll the public Testnet reset prefixes and retain history in a local archive."""

import argparse
import http.client
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import testnet_archive as galexie
import testnet_backref as backref

STATE = ".reset-collection.json"
SCHEMA = "stellar-testnet-reset-collection-v1"
ERRORS = (OSError, ValueError, TypeError, ET.ParseError, http.client.HTTPException)


def load_state(path):
    if not os.path.lexists(path):
        return {}
    if path.is_symlink() or not path.is_file():
        raise ValueError("unsafe reset collection state")
    state = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=backref.unique_keys)
    if (not isinstance(state, dict) or state.get("schema") != SCHEMA
            or not isinstance(state.get("resets"), dict) or not state["resets"]):
        raise ValueError("invalid reset collection state")
    for date, objects in state["resets"].items():
        backref.validate_reset_date(date)
        if not isinstance(objects, dict):
            raise ValueError("invalid reset object inventory")
        for key, size in objects.items():
            galexie.object_key(date, key)
            if type(size) is not int or size <= 0:
                raise ValueError("invalid recorded object size")
    return state["resets"]


def save_state(path, resets):
    stage = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=STATE + ".", delete=False) as destination:
            stage = Path(destination.name)
            json.dump({"schema": SCHEMA, "resets": resets}, destination, sort_keys=True)
            destination.write("\n")
            galexie.sync_file(destination)
        os.replace(stage, path)
        galexie.sync_directory(path.parent)
    finally:
        if stage is not None and stage.exists():
            stage.unlink()


def saved(root, date, key, size):
    """Verify an existing immutable backup rather than overwrite or trust its name."""
    folder = root / galexie.backup_path(date, key)
    current = root
    for part in folder.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink in backup path")
        if not os.path.lexists(current):
            return False
        if not current.is_dir():
            raise ValueError("invalid backup directory")
    name = Path(key).name
    artifact, manifest = folder / name, folder / (name + ".backref.json")
    if (artifact.is_symlink() or manifest.is_symlink() or not artifact.is_file()
            or not manifest.is_file() or manifest.stat().st_size > galexie.MAX_MANIFEST_BYTES):
        raise ValueError("unsafe or incomplete existing backup")
    record = backref.verify(artifact, manifest)
    galexie.validate_backup_location(root, manifest, record)
    if record["artifact_size_bytes"] != size:
        raise ValueError("backup size differs from observed listing")
    return True


def poll(root, *, max_batches=100, max_bytes=1024**3,
         max_decoded_bytes=galexie.DEFAULT_DECODED_LIMIT, attempts=3):
    """Run one restartable observation; never delete or reuse a reset directory."""
    if (type(max_batches) is not int or max_batches < 1 or type(max_bytes) is not int
            or max_bytes < 1 or type(max_decoded_bytes) is not int or max_decoded_bytes < 12
            or type(attempts) is not int or not 1 <= attempts <= 8):
        raise ValueError("invalid collection limits")
    root = galexie.safe_directory(root, ())
    lock = root / ".reset-collection.lock"
    lock.mkdir()
    try:
        path = root / STATE
        resets = load_state(path)
        previous = max(resets, default=None)
        visible = sorted(entry["reset_date"] for entry in
                         galexie.list_resets(attempts=attempts)["entries"])
        if not visible:
            raise ValueError("no public reset prefixes observed")
        # Bootstrap at the latest visible epoch; bulk historical backfill is separate.
        new = ([date for date in visible if date > previous] if previous else [visible[-1]])
        for date in new:
            resets[date] = {}
        save_state(path, resets)  # Remember the rollover even if a later request fails.
        report = {
            "previous_latest_reset": previous,
            "latest_observed_reset": max(resets),
            "new_reset_dates": new if previous else [],
            "tracked_resets": sorted(resets),
            "missing_prefixes": sorted(set(resets) - set(visible)),
            "downloaded": 0, "already_saved": 0, "pending": 0, "errors": [],
            "scope": "Observed public prefixes and object keys only; reset timing and terminal coverage are not established.",
        }

        def error(date, exc, key=None):
            report["errors"].append({"reset_date": date, "key": key, "error": str(exc)})

        # Snapshot every tracked prefix before downloading, including superseded ones.
        # A disappearing key remains in the saved inventory and can still be retried.
        for date in sorted(resets):
            try:
                entries = galexie.all_entries(date, attempts=attempts)
                observed = {entry["key"]: entry["size_bytes"] for entry in entries}
                for key, size in observed.items():
                    if key in resets[date] and resets[date][key] != size:
                        error(date, "listed size changed; retaining original observation", key)
                    else:
                        resets[date][key] = size
                save_state(path, resets)
            except ERRORS as exc:
                error(date, exc)

        budget = max_batches
        # Prior epochs get first opportunity to save their remaining exports.
        for date in sorted(resets):
            keys = sorted(resets[date], key=lambda key: galexie.object_key(date, key)[1:])
            for key in keys:
                size = resets[date][key]
                try:
                    if saved(root, date, key, size):
                        report["already_saved"] += 1
                        continue
                    if budget == 0:
                        report["pending"] += 1
                        continue
                    budget -= 1
                    if size > max_bytes:
                        raise ValueError("listed object exceeds download limit")
                    galexie.collect(date, key, root, size, attempts=attempts,
                                    max_decoded_bytes=max_decoded_bytes)
                    if not saved(root, date, key, size):
                        raise ValueError("collector did not publish backup")
                    report["downloaded"] += 1
                except ERRORS as exc:
                    report["pending"] += 1
                    error(date, exc, key)
        report["failed"] = len(report["errors"])
        return report
    finally:
        lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--max-batches", type=int, default=100,
                        help="Maximum download attempts per poll")
    parser.add_argument("--max-bytes", type=int, default=1024**3)
    parser.add_argument("--max-decoded-bytes", type=int, default=galexie.DEFAULT_DECODED_LIMIT)
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    try:
        report = poll(args.archive, max_batches=args.max_batches, max_bytes=args.max_bytes,
                      max_decoded_bytes=args.max_decoded_bytes, attempts=args.attempts)
        print(json.dumps(report, indent=2))
        return 1 if report["failed"] else 0
    except ERRORS as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
