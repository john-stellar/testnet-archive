"""Capture contract history from retained, reset-qualified XDR without an explorer."""

import base64
from datetime import datetime, timezone
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from stellar_sdk import StrKey, xdr

import testnet_archive as archive
import testnet_backref as backref
from ledger_chain import BatchChain
from ledger_changes import extract_ledger_changes
from contract_state import reconstruct_contract_state

MAX_PACKAGE = 128 * 1024**2
MAX_MEMBER = 32 * 1024**2
DEFAULT_SCAN_BYTES = 4 * 1024**3
DEFAULT_REPLAY_BYTES = 4 * 1024**3
search = import_module("tools.search-index")


def discover_batches(root, reset):
    """Enumerate only the requested reset's canonical retained backup folders."""
    reset = backref.validate_reset_date(reset)
    root = Path(root).resolve(strict=True)
    scope = root / reset
    if scope.is_symlink() or not scope.is_dir():
        raise ValueError("No retained backup directory for this reset.")
    pairs = []
    for manifest in sorted(scope.glob("*/*.backup/*.backref.json")):
        if manifest.is_symlink() or not manifest.is_file():
            raise ValueError("Unsafe retained manifest.")
        with manifest.open("rb") as source:
            raw = source.read(archive.MAX_MANIFEST_BYTES + 1)
        if len(raw) > archive.MAX_MANIFEST_BYTES:
            raise ValueError("Retained manifest exceeds its limit.")
        metadata = json.loads(raw)
        archive.validate_backup_location(root, manifest, metadata)
        if metadata["reset_date"] != reset:
            raise ValueError("Retained manifest reset mismatch.")
        artifact = manifest.with_name(manifest.name.removesuffix(".backref.json"))
        if artifact.is_symlink() or not artifact.is_file():
            raise ValueError("Incomplete retained backup.")
        pairs.append((artifact, manifest))
    if not pairs:
        raise ValueError("No retained Galexie batches for this reset.")
    return pairs


def copy_bounded(source, target, limit):
    count = 0
    with Path(source).open("rb") as incoming, Path(target).open("xb") as outgoing:
        while chunk := incoming.read(1024 * 1024):
            count += len(chunk)
            if count > limit:
                raise ValueError("Retained capture exceeds the configured scan byte limit.")
            outgoing.write(chunk)
    return count


def records_from_spool(spool):
    spool.seek(0)
    while size := spool.read(4):
        if len(size) != 4:
            raise ValueError("Truncated replay spool.")
        payload = spool.read(struct.unpack(">I", size)[0])
        if len(payload) != struct.unpack(">I", size)[0]:
            raise ValueError("Truncated replay record.")
        yield xdr.LedgerCloseMeta.from_xdr_bytes(payload)


def observed_code(record):
    """Return exact, hash-checked executable bytes actually present in the metadata."""
    for stream in extract_ledger_changes(record):
        for change in stream.changes:
            if change.change_type not in (0, 1, 3, 4):
                continue
            key = xdr.LedgerKey.from_xdr_bytes(change.ledger_key_xdr)
            if key.type != xdr.LedgerEntryType.CONTRACT_CODE:
                continue
            original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
            entry = getattr(original, {0:"created", 1:"updated", 3:"state", 4:"restored"}[change.change_type])
            code = entry.data.contract_code.code
            digest = key.contract_code.hash.hash.hex()
            if hashlib.sha256(code).hexdigest() != digest:
                raise ValueError("Recorded contract code does not match its ledger key hash.")
            yield digest, code


def instance_wasm(key, value):
    if key.type != xdr.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE or value is None:
        return None
    executable = value.instance.executable
    return (executable.wasm_hash.to_xdr_bytes().hex()
            if executable.type.name == "CONTRACT_EXECUTABLE_WASM" else None)


def state_snapshot(field, address, first, last):
    """Represent replayed state without conflating partial and complete history."""
    coverage = {"status": field.state.value, "first_ledger": first, "last_ledger": last,
                "complete_history": False, "live_state_complete": False}
    rows = []
    wasm = None
    if field.value is not None:
        coverage["complete_history"] = field.value.complete_history
        coverage["live_state_complete"] = field.value.live_state_complete
        for item in field.value.entries:
            key = xdr.LedgerKey.from_xdr_bytes(item.key_xdr).contract_data
            entry = xdr.LedgerEntry.from_xdr_bytes(item.entry_xdr).data.contract_data
            is_instance = key.key.type == xdr.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE
            if is_instance:
                wasm = instance_wasm(key.key, entry.val)
            rows.append({"owner":address, "key":key.key.to_xdr(), "value":entry.val.to_xdr(),
                         "keyHash":hashlib.sha256(item.key_xdr).hexdigest(),
                         "durability":"instance" if is_instance else key.durability.name.lower(),
                         "updated_ledger":item.last_recorded_ledger,
                         "live_until_ledger":item.live_until_ledger,
                         "expired":True if item.liveness == "expired" else
                                   False if item.liveness == "live" else None})
    return coverage, rows, wasm


def capture_retained(address, reset, destination, pairs, *,
                     max_scan_bytes=DEFAULT_SCAN_BYTES,
                     max_replay_bytes=DEFAULT_REPLAY_BYTES):
    """Scan every supplied original batch; package matching history and observed code.

    The operator chooses the retained source set. Gaps never become an empty
    baseline; state is replayed only across the latest contiguous suffix.
    """
    from tools.contract.capture import invocation_arguments
    if not StrKey.is_valid_contract(address):
        raise ValueError("Enter a valid Stellar C contract address.")
    reset = backref.validate_reset_date(reset)
    destination = Path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    if any(type(limit) is not int or limit < 1 for limit in (max_scan_bytes,max_replay_bytes)):
        raise ValueError("Capture limits must be positive integers.")
    if not pairs:
        raise ValueError("No retained source batches.")
    if len(pairs) > 10000:
        raise ValueError("Too many batches in one capture; use a bounded source set.")

    with tempfile.TemporaryDirectory(prefix=".contract-", dir=destination.parent) as folder:
        root = Path(folder)
        staged = []
        scanned_bytes = 0
        for ordinal, (artifact, manifest) in enumerate(pairs):
            artifact, manifest = Path(artifact), Path(manifest)
            if any(path.is_symlink() or not path.is_file() for path in (artifact,manifest)):
                raise ValueError("Unsafe or incomplete retained batch.")
            target = root / str(ordinal)
            target.mkdir()
            saved_artifact = target / artifact.name
            saved_manifest = target / (artifact.name + ".backref.json")
            scanned_bytes += copy_bounded(artifact,saved_artifact,max_scan_bytes-scanned_bytes)
            scanned_bytes += copy_bounded(manifest,saved_manifest,
                                          min(archive.MAX_MANIFEST_BYTES,max_scan_bytes-scanned_bytes))
            metadata, manifest_digest = backref.verify_with_manifest_digest(saved_artifact,saved_manifest)
            if metadata["reset_date"] != reset:
                raise ValueError("Retained batch belongs to another reset.")
            bounds = metadata["ledger_range"]
            staged.append((bounds["first"],bounds["last"],saved_artifact,saved_manifest,metadata,manifest_digest))
        staged.sort(key=lambda item: item[:2])
        if any(right[0] <= left[1] for left,right in zip(staged,staged[1:])):
            raise ValueError("Overlapping retained ranges require explicit conflict resolution.")

        candidates, scanned, versions, events, deployments, invocations = [], [], [], [], [], {}
        transactions, desired_code = set(), set()
        created = None
        code_files = {}
        first = last = None
        chain = BatchChain()
        with tempfile.TemporaryFile(dir=root) as spool:
            for start,end,artifact,manifest,metadata,manifest_digest in staged:
                if last is None or start != last + 1:
                    first = start
                    spool.seek(0)
                    spool.truncate()
                    chain = BatchChain()
                last = end
                ledger_rows = []
                code_hashes = set()
                def receive(record):
                    chain.add(record)
                    payload = record.to_xdr_bytes()
                    if spool.tell() + 4 + len(payload) > max_replay_bytes:
                        raise ValueError("Contiguous replay exceeds the configured byte limit.")
                    spool.write(struct.pack(">I",len(payload)))
                    spool.write(payload)
                    ledger_rows.append(search.ledger_entry(record))
                    for digest,code in observed_code(record):
                        code_hashes.add(digest)
                        if digest not in code_files:
                            code_file = root / (digest + ".wasm")
                            code_file.write_bytes(code)
                            code_files[digest] = code_file
                archive.verify_sequences(artifact,start,end,MAX_PACKAGE,on_record=receive)
                relevant = False
                for ledger in ledger_rows:
                    sequence = ledger["sequence"]
                    if address in ledger.get("contract_addresses", ()):
                        relevant = True
                    for tx_hash, refs in ledger.get("transaction_contract_addresses", {}).items():
                        if address in refs:
                            transactions.add((sequence,tx_hash))
                            relevant = True
                    for tx_hash, observations in ledger.get("transaction_contract_deployments", {}).items():
                        for item in observations:
                            if item["address"] == address:
                                relevant = True
                                transactions.add((sequence,tx_hash))
                                deployments.append({"ledger":sequence,"transaction":tx_hash,**item})
                                time = int(ledger["close_time"])
                                created = time if created is None else min(created,time)
                                if item["metadata"]["wasm_sha256"]:
                                    desired_code.add(item["metadata"]["wasm_sha256"])
                    for tx_hash, observations in ledger.get("transaction_contract_storage", {}).items():
                        for item in observations:
                            if item["address"] != address:
                                continue
                            relevant = True
                            transactions.add((sequence,tx_hash))
                            key = xdr.SCVal.from_xdr_bytes(bytes.fromhex(item["key_xdr"]))
                            if key.type == xdr.SCValType.SCV_LEDGER_KEY_CONTRACT_INSTANCE and item["value_xdr"]:
                                value = xdr.SCVal.from_xdr_bytes(bytes.fromhex(item["value_xdr"]))
                                wasm = instance_wasm(key,value)
                                versions.append({"ledger":sequence,"transaction":tx_hash,
                                                 "change_index":item["change_index"],"wasm":wasm})
                                if wasm:
                                    desired_code.add(wasm)
                    for tx_hash, observations in ledger.get("transaction_contract_events", {}).items():
                        for item in observations:
                            if item["address"] == address:
                                relevant = True
                                transactions.add((sequence,tx_hash))
                                events.append({"ledger":sequence,"transaction":tx_hash,**item})
                if relevant:
                    invocations.update(invocation_arguments({row["sequence"]:row for row in ledger_rows},address))
                index = {
                    "schema":search.SCHEMA,"reset_date":reset,"captured_at_utc":metadata["captured_at_utc"],
                    "artifact_sha256":metadata["artifact_sha256"],"manifest_sha256":manifest_digest,
                    "source_uri":metadata["source_uri"],
                    "record_verification":{"xdr":"canonical-round-trip","sequence":"exact-inclusive-range",
                                           "first":start,"last":end},
                    "ledgers":ledger_rows,
                }
                scanned.append({"first":start,"last":end,"artifact_sha256":metadata["artifact_sha256"],
                                "manifest_sha256":manifest_digest,"source_uri":metadata["source_uri"]})
                if relevant or code_hashes:
                    index_path = artifact.parent / "index.json"
                    with index_path.open("w",encoding="utf-8") as stream:
                        json.dump(index,stream,separators=(",",":"))
                    candidates.append((start,end,artifact,manifest,index_path,relevant,code_hashes))
                else:
                    shutil.rmtree(artifact.parent)
            state = reconstruct_contract_state(records_from_spool(spool),reset,address,first,last)
        replay, storage, state_wasm = state_snapshot(state,address,first,last)
        if state_wasm:
            desired_code.add(state_wasm)
        if not any(item[5] for item in candidates):
            raise ValueError("No contract references observed in the supplied retained batches.")
        selected = [item for item in candidates if item[5] or item[6] & desired_code]
        available_code = sorted(desired_code & code_files.keys())
        coverage = {"contract":address,"network":"Stellar Testnet","reset_date":reset,
                    "snapshot_source":"retained-xdr","captured_at_utc":datetime.now(timezone.utc).isoformat(),
                    "indexed_ledgers":sum(end-start+1 for start,end,*_ in selected),
                    "search_indexes":len(selected),"indexed_transactions":len(transactions),
                    "storage_entries":len(storage),"indexed_events":len(events),
                    "deployment_observations":deployments,"state_replay":replay,
                    "scanned_ranges":scanned,"wasm_available":available_code,
                    "wasm_unavailable":sorted(desired_code-set(available_code))}
        summary = {"contract":address,"created":created,"wasm":state_wasm}
        package = root / "archive.zip"
        total_json = 0
        with ZipFile(package,"w",ZIP_DEFLATED,allowZip64=False) as output:
            def write_json(name,value):
                nonlocal total_json
                payload = json.dumps(value,separators=(",",":")).encode("utf-8")
                total_json += len(payload)
                if len(payload) > MAX_MEMBER or total_json > MAX_PACKAGE:
                    raise ValueError("Contract JSON exceeds browser archive limits.")
                output.writestr(name,payload)
            for name,value in (("coverage.json",coverage),("invocations.json",invocations),
                               ("archive/contract.json",summary),("archive/storage.json",storage),
                               ("archive/events.json",events),("archive/versions.json",versions)):
                write_json(name,value)
            output.writestr("README.md","Source: retained original ledger XDR. State is a replay of the latest "
                            "contiguous supplied range; inspect coverage.json for gaps and availability. "
                            "Manifest and header checks do not establish independent consensus authenticity.\n")
            for start,_,artifact,manifest,index_path,*_ in selected:
                prefix = f"ledgers/{start}/"
                total_json += index_path.stat().st_size
                if index_path.stat().st_size > MAX_MEMBER or total_json > MAX_PACKAGE:
                    raise ValueError("Contract JSON exceeds browser archive limits.")
                output.write(index_path,prefix+f"ledger-{start}.search.json")
                output.write(artifact,prefix+artifact.name)
                output.write(manifest,prefix+manifest.name)
            for digest in available_code:
                output.write(code_files[digest],"archive/"+digest+".wasm")
        if package.stat().st_size > MAX_PACKAGE:
            raise ValueError("Contract package exceeds the browser archive size limit.")
        os.link(package,destination)
    return coverage
