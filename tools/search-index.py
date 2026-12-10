#!/usr/bin/env python3
"""Export a searchable index of one byte-checked, sequence-checked Galexie batch."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import argparse
import base64
import datetime as dt
import json
from enum import Enum
from pathlib import Path

from stellar_sdk import StrKey, xdr

from collections import Counter

from ledger_order import transaction_fee_rows, ordered_transactions, _envelopes, envelope_hash
from event_order import ordered_events
from contract_activity import indexedContractActivity
from account_activity import indexedAccountActivity
from contract_events import (indexedContractDiagnostics, indexedContractEvents,
                             indexedDiagnosticAvailability)
from contract_deployments import indexedContractDeployments
from contract_storage import indexedContractStorage
from contract_lifecycle import indexedContractLifecycle
from transaction_xdr import indexedTransactionXdr
from operation_offers import indexedOperationOffers
from operation_results import indexedOperationResults
from invocation_results import indexedInvocationResults
from operation_trustlines import indexedOperationTrustlines
from operation_claimable_balances import indexedOperationClaimableBalances
from transaction_operations import indexedTransactionOperations
from transaction_changes import indexedTransactionChanges
from account_balance_changes import indexedAccountBalanceChanges
from account_configuration_changes import indexedAccountConfigurationChanges
from account_lifecycle import indexedAccountLifecycle
from transaction_conditions import indexedTransactionConditions
from transaction_signatures import indexedTransactionSignatures
from transaction_envelopes import indexedTransactionEnvelopes
import testnet_backref as backref
from testnet_archive import DEFAULT_DECODED_LIMIT, verify_sequences

SCHEMA = "stellar-testnet-search-v1"


def ledger_addresses(record):
    """Collect typed public account and contract references, never arbitrary hashes."""
    accounts, muxed_accounts, contracts = set(), set(), set()

    def add_muxed(payload):
        # XDR stores the uint64 ID before the Ed25519 key; StrKey reverses
        # those fields. Keep all eight ID bytes, including zero.
        key, muxed_id = payload[8:], payload[:8]
        accounts.add(StrKey.encode_ed25519_public_key(key))
        muxed_accounts.add(StrKey.encode_med25519_public_key(key + muxed_id))

    pending = [record]
    while pending:
        value = pending.pop()
        if isinstance(value, (list, tuple)):
            pending.extend(value)
            continue
        if not type(value).__module__.startswith("stellar_sdk.xdr."):
            continue
        if isinstance(value, xdr.PublicKey):
            accounts.add(StrKey.encode_ed25519_public_key(value.ed25519.uint256))
        elif isinstance(value, xdr.MuxedAccount):
            if value.ed25519 is not None:
                accounts.add(StrKey.encode_ed25519_public_key(value.ed25519.uint256))
            elif value.med25519 is not None:
                add_muxed(value.med25519.to_xdr_bytes())
        elif isinstance(value, xdr.SCAddress):
            if value.type == xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT:
                contracts.add(StrKey.encode_contract(value.to_xdr_bytes()[-32:]))
            elif value.type.name == "SC_ADDRESS_TYPE_MUXED_ACCOUNT":
                add_muxed(value.to_xdr_bytes()[4:])
        elif type(value).__name__ == "ContractID":
            contracts.add(StrKey.encode_contract(value.to_xdr_bytes()))
        if hasattr(value, "__dict__"):
            pending.extend(vars(value).values())
    return {"account_addresses": sorted(accounts),
            "muxed_account_addresses": sorted(muxed_accounts),
            "contract_addresses": sorted(contracts)}


def transaction_results(arm):
    """Project recorded result codes, without inferring success from envelopes."""
    def code_fields(code):
        return {"code": code.value, "name": code.name}

    results, ambiguous = {}, set()
    for processing in arm.tx_processing:
        pair = processing.result
        digest = pair.transaction_hash.hash.hex()
        if digest in results:
            ambiguous.add(digest)
        result = pair.result.result
        details = code_fields(result.code)
        if result.code in (xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS,
                           xdr.TransactionResultCode.txFEE_BUMP_INNER_FAILED):
            details["inner"] = code_fields(result.inner_result_pair.result.result.code)
        results[digest] = details
    return {digest: details for digest, details in results.items()
            if digest not in ambiguous}


def additional_header_fields(header):
    """Retain recorded header values without interpreting them as verified."""
    return {
        "bucket_list_hash": header.bucket_list_hash.hash.hex(),
        "skip_list": [digest.hash.hex() for digest in header.skip_list],
        "total_coins": str(header.total_coins.int64),
        "fee_pool": str(header.fee_pool.int64),
        "inflation_seq": header.inflation_seq.uint32,
        "id_pool": str(header.id_pool.uint64),
        "base_fee": header.base_fee.uint32,
        "base_reserve": header.base_reserve.uint32,
        "max_tx_set_size": header.max_tx_set_size.uint32,
    }


def decoded_header_value(value):
    """Render every decoded SDK field without rounding XDR integers."""
    if isinstance(value, Enum):
        return value.name
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (list, tuple)):
        return [decoded_header_value(item) for item in value]
    return {key: decoded_header_value(item) for key, item in vars(value).items()}


def ledger_activity_counts(record, arm):
    """Report counts only for streams that can be interpreted from this record."""
    try:
        transactions = ordered_transactions(record)
    except ValueError:
        # Search indexes also accept historical records with incomplete
        # envelope/result pairs. Do not turn missing submitted operations
        # into a misleading zero, or discard independently available events.
        try:
            return {"event_count": sum(len(ordered_events(tx.tx_apply_processing)[0])
                                       for tx in arm.tx_processing)}
        except ValueError:
            return {}
    return {
        "operation_count": sum(len(tx.operations) for tx in transactions),
        "event_count": sum(len(tx.events) for tx in transactions),
    }


def transaction_source(envelope):
    """Read the sequence-bearing source, not the fee sponsor of a fee bump."""
    kind = envelope.type
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        tx = envelope.v0.tx
        source = StrKey.encode_ed25519_public_key(tx.source_account_ed25519.uint256)
    else:
        if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
            tx = envelope.v1.tx
        elif kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
            tx = envelope.fee_bump.tx.inner_tx.v1.tx
        else:
            raise ValueError("Unsupported transaction envelope")
        account = tx.source_account
        if account.ed25519 is not None:
            source = StrKey.encode_ed25519_public_key(account.ed25519.uint256)
        else:
            raw = account.med25519.to_xdr_bytes()
            source = StrKey.encode_med25519_public_key(raw[8:] + raw[:8])
    return {"source_account": source,
            "sequence_number": str(int.from_bytes(tx.seq_num.to_xdr_bytes(), "big", signed=True))}


def indexedTransactionSources(record, arm):
    """Project only uniquely matched sequence-bearing transaction envelopes."""
    counts = Counter(tx.result.transaction_hash.hash for tx in arm.tx_processing)
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] == 1:
            matches[digest] = None if digest in matches else envelope
    sources = {digest.hex(): transaction_source(envelope)
               for digest, envelope in matches.items() if envelope is not None}
    return {"transaction_sources": sources} if sources else {}


def ledger_entry(record):
    arm = {0: record.v0, 1: record.v1, 2: record.v2}.get(record.v)
    if arm is None:
        raise ValueError("unsupported LedgerCloseMeta version")
    header = arm.ledger_header.header
    success_codes = (xdr.TransactionResultCode.txSUCCESS,
                     xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS)
    successful = sum(tx.result.result.result.code in success_codes
                     for tx in arm.tx_processing)
    results = transaction_results(arm)
    contract_activity = indexedContractActivity(record, arm)
    events = indexedContractEvents(arm)
    diagnostics = indexedContractDiagnostics(arm)
    diagnostic_availability = indexedDiagnosticAvailability(arm)
    addresses = ledger_addresses(record)
    account_activity = indexedAccountActivity(record, arm)
    for field, rows in account_activity.items():
        ledger_field = field.removeprefix("transaction_")
        addresses[ledger_field] = sorted(set(addresses[ledger_field]).union(*rows.values()))
    addresses["contract_addresses"] = sorted(set(addresses["contract_addresses"]).union(
        *(refs for refs in contract_activity.values()),
        (event["address"] for rows in events.values() for event in rows),
        (event["address"] for rows in diagnostics.values() for event in rows)))
    return {
        "sequence": header.ledger_seq.uint32,
        "ledger_header": {
            "decoded": json.dumps(decoded_header_value(header), indent=2),
            "xdr": base64.b64encode(header.to_xdr_bytes()).decode("ascii"),
        },
        "successful_transaction_count": successful,
        "failed_transaction_count": len(arm.tx_processing) - successful,
        "header_fields": additional_header_fields(header),
        "ledger_hash": arm.ledger_header.hash.hash.hex(),
        "previous_ledger_hash": header.previous_ledger_hash.hash.hex(),
        "close_time": str(int.from_bytes(header.scp_value.close_time.to_xdr_bytes(), "big")),
        "protocol_version": header.ledger_version.uint32,
        "tx_set_hash": header.scp_value.tx_set_hash.hash.hex(),
        "tx_set_result_hash": header.tx_set_result_hash.hash.hex(),
        "base_fee": header.base_fee.uint32,
        "base_reserve": header.base_reserve.uint32,
        "max_tx_set_size": header.max_tx_set_size.uint32,
        "soroban_resources": (
            {"state": "unsupported"} if record.v == 0 else {
                "state": "available",
                # Preserve the full unsigned 64-bit value in JSON.
                "live_state_bytes": str(int.from_bytes(
                    arm.total_byte_size_of_live_soroban_state.to_xdr_bytes(), "big")),
                "evicted_key_count": len(arm.evicted_keys),
            }
        ),
        **addresses,
        **ledger_activity_counts(record, arm),
        **account_activity,
        **({"transaction_contract_addresses": contract_activity} if contract_activity else {}),
        **({"transaction_contract_events": events} if events else {}),
        **({"transaction_contract_diagnostics": diagnostics} if diagnostics else {}),
        **({"transaction_diagnostic_availability": diagnostic_availability} if diagnostic_availability else {}),
        **indexedContractDeployments(record, arm),
        **indexedContractStorage(record, arm),
        **indexedContractLifecycle(record, arm),
        **indexedTransactionChanges(record, arm),
        **indexedAccountBalanceChanges(record, arm),
        **indexedAccountConfigurationChanges(record, arm),
        **indexedAccountLifecycle(record, arm),
        **indexedTransactionConditions(record, arm),
        **indexedTransactionOperations(record, arm),
        **indexedOperationOffers(record, arm),
        **indexedOperationResults(record, arm),
        **indexedInvocationResults(record, arm),
        **indexedOperationTrustlines(record, arm),
        **indexedOperationClaimableBalances(record, arm),
        **indexedTransactionSignatures(record, arm),
        **indexedTransactionEnvelopes(record, arm),
        **indexedTransactionSources(record, arm),
        **({"transaction_results": results} if results else {}),
        **indexedTransactionXdr(record, arm),
        "transaction_fees": transaction_fee_rows(record),
        "transaction_hashes": [
            tx.result.transaction_hash.hash.hex() for tx in arm.tx_processing
        ],
    }


def build_index(artifact, manifest, max_decoded_bytes=DEFAULT_DECODED_LIMIT):
    metadata, manifest_digest = backref.verify_with_manifest_digest(artifact, manifest)
    bounds = metadata["ledger_range"]
    ledgers = []
    verify_sequences(artifact, bounds["first"], bounds["last"], max_decoded_bytes,
                     on_record=lambda record: ledgers.append(ledger_entry(record)))
    return {
        "schema": SCHEMA,
        "reset_date": metadata["reset_date"],
        "captured_at_utc": metadata["captured_at_utc"],
        "artifact_sha256": metadata["artifact_sha256"],
        "manifest_sha256": manifest_digest,
        "source_uri": metadata["source_uri"],
        # Only record a pass after the full canonical XDR and range check returns.
        "record_verification": {"xdr": "canonical-round-trip",
                                "sequence": "exact-inclusive-range",
                                "first": bounds["first"], "last": bounds["last"]},
        "ledgers": ledgers,
    }


def recent_feed(indexes):
    """Select bounded public activity from byte- and sequence-checked indexes."""
    def capture_time(index):
        return dt.datetime.fromisoformat(index["captured_at_utc"].replace("Z", "+00:00"))

    ledgers, transactions = [], []
    seen = {}
    for index in sorted(indexes, key=lambda item: (capture_time(item), item["reset_date"],
                                                   item["ledgers"][-1]["sequence"]), reverse=True):
        captured = capture_time(index).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        for ledger in reversed(index["ledgers"]):
            key = (index["reset_date"], ledger["sequence"])
            hashes = tuple(ledger["transaction_hashes"])
            if key in seen:
                if seen[key] != hashes:
                    raise ValueError("conflicting transaction hashes for a reset-qualified ledger")
                continue
            seen[key] = hashes
            row = {"reset_date": key[0], "sequence": key[1], "captured_at_utc": captured}
            if len(ledgers) < 10:
                ledgers.append({**row, "transaction_count": len(hashes)})
            for digest in dict.fromkeys(hashes):
                if len(transactions) < 10:
                    transactions.append({**row, "hash": digest})
    return {"schema": "stellar-testnet-recent-imports-v1",
            "ledgers": ledgers, "transactions": transactions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("additional", type=Path, nargs="*", help="Additional artifact/manifest pairs in recent mode")
    parser.add_argument("--recent", action="store_true", help="Export bounded recent activity instead of one search index")
    parser.add_argument("--max-decoded-bytes", type=int, default=DEFAULT_DECODED_LIMIT)
    args = parser.parse_args()
    try:
        if args.additional and (not args.recent or len(args.additional) % 2):
            raise ValueError("additional paths must be artifact/manifest pairs in --recent mode")
        paths = [args.artifact, args.manifest, *args.additional]
        indexes = [build_index(artifact, manifest, args.max_decoded_bytes)
                   for artifact, manifest in zip(paths[::2], paths[1::2])]
        index = recent_feed(indexes) if args.recent else indexes[0]
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
    print(json.dumps(index, separators=(",", ":")))


if __name__ == "__main__":
    main()
