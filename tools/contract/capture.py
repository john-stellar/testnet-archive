#!/usr/bin/env python3
"""Capture a reset-qualified Testnet contract as an offline archive ZIP."""

import argparse
import base64
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import tools  # Configure topic-grouped imports.
from stellar_sdk import Address, StrKey, xdr

import testnet_archive as archive
from datalake_discovery import BUCKET, PREFIX, NS, object_key, request, retry
from testnet_backref import validate_reset_date

build_index = import_module("tools.search-index").build_index
ORIGIN = "https://api.stellar.expert"
API_PATH = "/explorer/testnet/"
MAX_RESPONSE = 32 * 1024**2


def expert_get(path):
    url = urlsplit(path)
    if url.scheme or url.netloc or url.fragment or not url.path.startswith(API_PATH):
        raise ValueError("Invalid StellarExpert pagination URL.")
    def fetch():
        with request(ORIGIN + path) as response:
            data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            raise ValueError("StellarExpert response exceeds 32 MiB.")
        return data
    return retry(fetch)


def expert_records(path, get):
    seen = set()
    for _ in range(500):
        if path in seen:
            raise ValueError("Repeated StellarExpert pagination URL.")
        seen.add(path)
        result = json.loads(get(path))
        records = result["_embedded"]["records"]
        if not isinstance(records, list):
            raise ValueError("Invalid StellarExpert records.")
        yield from records
        following = result.get("_links", {}).get("next", {}).get("href")
        if not records or not following:
            return
        path = following
    raise ValueError("StellarExpert lookup exceeded 500 pages.")


def ledger_key(reset, sequence):
    partition = sequence // 64000 * 64000
    directory = f"{0xffffffff - partition:08X}--{partition}-{partition + 63999}/"
    prefix = PREFIX + reset + "/" + directory
    # Reverse sequence ordering makes the first key starting at or before
    # the requested ledger the only possible covering non-overlapping batch.
    params = urlencode({"list-type": 2, "prefix": prefix, "max-keys": 2,
                        "start-after": prefix + f"{0xffffffff - sequence:08X}--"})
    def fetch():
        with request(BUCKET + "/?" + params) as response:
            return response.read(64 * 1024 + 1)
    raw = retry(fetch)
    if len(raw) > 64 * 1024:
        raise ValueError("Galexie listing exceeds 64 KiB.")
    for item in ElementTree.fromstring(raw).findall(NS + "Contents"):
        name = item.findtext(NS + "Key")
        if not name or not name.startswith(prefix):
            raise ValueError("Galexie listing returned an unexpected object.")
        key = directory + name.removeprefix(prefix)
        _, first, last = object_key(reset,key)
        if first <= sequence <= last:
            return key
    raise ValueError(f"No Galexie export covers ledger {sequence} in reset {reset}.")


def collect_index(reset, key, transactions, address, root):
    try:
        result = archive.collect(reset, key, root, 32 * 1024**2, max_decoded_bytes=128 * 1024**2)
    except OSError as error:
        raise ValueError(f"Cannot retrieve {key} from reset {reset}: {error}") from error
    index = build_index(Path(result["artifact"]), Path(result["manifest"]), 128 * 1024**2)
    ledgers = {ledger["sequence"]: ledger for ledger in index["ledgers"]}
    for tx in transactions:
        ledger = ledgers[tx["ledger"]]
        if (address not in ledger["transaction_contract_addresses"].get(tx["hash"], ())
                or int(ledger["close_time"]) != tx["ts"]):
            raise ValueError(f"Contract transaction {tx['hash']} does not match ledger {tx['ledger']} in reset {reset}.")
    return index, result


def storage_evidence(storage, ledgers, address):
    values_by_time = {}
    for ledger in ledgers:
        values_by_time[int(ledger["close_time"])] = {
            (row["key_xdr"], row["value_xdr"])
            for changes in ledger["transaction_contract_storage"].values() for row in changes
            if row["address"] == address
        }
    corroborated = []
    for entry in storage:
        if entry["owner"] != address:
            raise ValueError("Storage snapshot includes a different contract.")
        key, value = (base64.b64decode(entry[field], validate=True) for field in ("key", "value"))
        for payload in (key, value):
            if xdr.SCVal.from_xdr_bytes(payload).to_xdr_bytes() != payload:
                raise ValueError("Storage snapshot contains noncanonical XDR.")
        if (key.hex(), value.hex()) in values_by_time.get(entry["updated"], ()):
            corroborated.append(entry["keyHash"])
    return corroborated


def invocation_arguments(ledgers, address):
    invocations = {}
    for sequence, ledger in ledgers.items():
        for tx_hash, hosts in ledger.get("transaction_operation_host_functions", {}).items():
            if not any(host and host.get("target") == address for host in hosts):
                continue
            packed = ledger.get("transaction_xdr", {}).get(tx_hash, {}).get("envelope_xdr")
            if not packed:
                continue
            envelope = xdr.TransactionEnvelope.from_xdr(packed)
            transaction = (envelope.v1 or envelope.fee_bump.tx.inner_tx.v1).tx
            for position, operation in enumerate(transaction.operations):
                host = operation.body.invoke_host_function_op
                invocation = host.host_function.invoke_contract if host else None
                if invocation and Address.from_xdr_sc_address(invocation.contract_address).address == address:
                    invocations[f"{sequence}/{tx_hash}/{position}"] = [arg.to_xdr() for arg in invocation.args]
    return invocations


def capture_contract(address, reset, destination, *, get=expert_get, locate=ledger_key, collect=collect_index):
    if not StrKey.is_valid_contract(address):
        raise ValueError("Enter a valid Stellar C contract address.")
    validate_reset_date(reset)
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    endpoint = API_PATH + "contract/" + address
    sources = {
        "contract": endpoint,
        "history": API_PATH + "tx?" + urlencode({"address": address, "limit": 100}),
        "storage": API_PATH + "contract-state/" + address + "?limit=100&order=asc",
        "versions": endpoint + "/version?limit=100",
        "events": endpoint + "/events?limit=100",
    }
    summary = json.loads(get(endpoint))
    if summary["contract"] != address:
        raise ValueError("StellarExpert returned a different contract.")
    snapshots = {name: list(expert_records(sources[name], get)) for name in ("storage", "versions", "events")}
    if len({entry["keyHash"] for entry in snapshots["storage"]}) != len(snapshots["storage"]) or (
        len(snapshots["storage"]) != summary["storage_entries"]
    ):
        raise ValueError("Storage listing changed during capture. Retry to save a consistent snapshot.")
    by_ledger = defaultdict(list)
    history = list(expert_records(sources["history"], get))
    if not history or len({tx["hash"] for tx in history}) != len(history):
        raise ValueError("StellarExpert returned empty or duplicate contract transactions.")
    for transaction in history:
        by_ledger[transaction["ledger"]].append(transaction)
    for version in snapshots["versions"]:
        by_ledger[int(version["operation"]) >> 32]
    wasm_hashes = sorted({item["wasm"] for item in [summary, *snapshots["versions"]] if item.get("wasm")})
    wasm = {}
    for digest in wasm_hashes:
        if not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Invalid contract Wasm digest.")
        binary = get(API_PATH + "contract-wasm/" + digest)
        if not binary.startswith(b"\0asm") or hashlib.sha256(binary).hexdigest() != digest:
            raise ValueError("Downloaded Wasm does not match its advertised hash.")
        wasm[digest] = binary

    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        root = Path(scratch)
        def load(entry):
            key, transactions = entry
            return collect(reset, key, transactions, address, root)
        with ThreadPoolExecutor(max_workers=6) as pool:
            by_batch = defaultdict(list)
            for sequence, key in zip(by_ledger,pool.map(lambda sequence: locate(reset,sequence),by_ledger),strict=True):
                by_batch[key].extend(by_ledger[sequence])
            indexes = list(pool.map(load, sorted(by_batch.items())))
        ledgers = {ledger["sequence"]: ledger for index, _ in indexes for ledger in index["ledgers"]}
        deployments = [
            {"ledger": sequence, "transaction": tx_hash, **item}
            for sequence, ledger in ledgers.items()
            for tx_hash, rows in ledger["transaction_contract_deployments"].items()
            for item in rows if item["address"] == address
        ]
        if not any(int(ledgers[row["ledger"]]["close_time"]) == summary["created"] for row in deployments):
            raise ValueError("The deployment was not found in the selected reset's ledger exports.")
        coverage = {
            "contract": address, "network": "Stellar Testnet", "reset_date": reset,
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "stellar_expert_sources": {name: ORIGIN + path for name, path in sources.items()},
            "indexed_transactions": len(history), "indexed_ledgers": len(ledgers), "search_indexes": len(indexes),
            "storage_entries": len(snapshots["storage"]), "indexed_events": len(snapshots["events"]),
            "deployment_observations": deployments, "wasm_sha256": summary.get("wasm"),
            "storage_keys_corroborated_in_xdr": storage_evidence(snapshots["storage"], ledgers.values(), address),
            "transaction_ledgers": [{key: tx[key] for key in ("ledger", "hash", "ts")} for tx in history],
        }
        package = root / "archive.zip"
        with ZipFile(package, "w", ZIP_DEFLATED) as output:
            output.writestr("coverage.json", json.dumps(coverage))
            output.writestr("invocations.json", json.dumps(invocation_arguments(ledgers,address)))
            output.writestr("README.md", "Open this ZIP in the Testnet Archive Contracts page. "
                            "It contains the original Galexie bytes, provenance, search indexes, "
                            "and a dated StellarExpert snapshot. Coverage is limited to those sources.\n")
            for name, data in {"contract": summary, **snapshots}.items():
                output.writestr(f"stellar-expert/{name}.json", json.dumps(data))
            for digest, binary in wasm.items():
                output.writestr(f"stellar-expert/{digest}.wasm", binary)
            for index, result in indexes:
                sequence = index["ledgers"][0]["sequence"]
                prefix = f"ledgers/{sequence}/"
                for field in ("artifact", "manifest"):
                    path = Path(result[field])
                    output.write(path, prefix + path.name)
                output.writestr(prefix + f"ledger-{sequence}.search.json", json.dumps(index))
        # Publish only a complete package and never replace an existing archive.
        os.link(package, destination)
    return coverage


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract")
    parser.add_argument("--reset", required=True)
    parser.add_argument("--out", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--archive-root", type=Path, help="Scan all retained backups for the selected reset without network access")
    source.add_argument("--batch", nargs=2, action="append", type=Path, metavar=("ARTIFACT","MANIFEST"),
                        help="Scan an explicitly supplied retained batch; repeat for multiple batches")
    source.add_argument("--stellar-expert", action="store_true", help="Opt into external explorer-assisted discovery")
    parser.add_argument("--max-scan-bytes", type=int, default=4*1024**3)
    parser.add_argument("--max-replay-bytes", type=int, default=4*1024**3)
    args = parser.parse_args()
    try:
        if args.stellar_expert:
            coverage = capture_contract(args.contract, args.reset, args.out)
        else:
            from tools.contract.retained import capture_retained, discover_batches
            pairs = args.batch or discover_batches(args.archive_root,args.reset)
            coverage = capture_retained(args.contract,args.reset,args.out,pairs,
                                        max_scan_bytes=args.max_scan_bytes,max_replay_bytes=args.max_replay_bytes)
    except (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError) as error:
        parser.exit(1, f"error: {error}\n")
    print(f"{args.out}: {coverage['indexed_ledgers']} ledgers, {coverage['indexed_transactions']} "
          f"transactions, {coverage['storage_entries']} storage entries.")


if __name__ == "__main__":
    main()
