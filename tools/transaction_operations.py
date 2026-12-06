"""Project submitted operation types and typed account references in original order."""

from collections import Counter

from stellar_sdk import StrKey, xdr

from activity_associations import collect_references
from ledger_order import _envelopes, _operations, envelope_hash
from operation_transfers import transfer_details
from operation_configuration import configuration_details
from operation_host_functions import host_function_details
from contract_authorization import authorization_details
from operation_raw import raw_operation_details


def operation_accounts(envelope, operation):
    """Include the effective source and typed account references in this operation only."""
    source = operation.source_account
    legacy_key = None
    if source is None:
        if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
            legacy_key = envelope.v0.tx.to_xdr_bytes()[:32]
        elif envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
            source = envelope.v1.tx.source_account
        else:
            source = envelope.fee_bump.tx.inner_tx.v1.tx.source_account
    references = collect_references((source, operation.body))
    accounts = {StrKey.encode_ed25519_public_key(key) for key in references.accounts}
    if legacy_key is not None:
        accounts.add(StrKey.encode_ed25519_public_key(legacy_key))
    accounts.update(StrKey.encode_med25519_public_key(key + identifier.to_bytes(8, "big"))
                    for key, identifier in references.muxed_accounts)
    return sorted(accounts)


def indexed_transaction_operations(record, arm):
    """Keep repeated operation types; omit missing or ambiguous transactions."""
    counts = Counter(p.result.transaction_hash.hash for p in arm.tx_processing)
    matches = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        if counts[digest] != 1:
            continue
        matches[digest] = None if digest in matches else envelope
    types, accounts, transfers, configuration, host_functions, raw = {}, {}, {}, {}, {}, {}
    authorizations = {}
    for digest, envelope in matches.items():
        if envelope is None:
            continue
        operations = _operations(envelope)
        types[digest.hex()] = [op.body.type.name for op in operations]
        raw_rows = [raw_operation_details(op) for op in operations]
        if any(row is not None for row in raw_rows):
            raw[digest.hex()] = raw_rows
        accounts[digest.hex()] = [operation_accounts(envelope, op) for op in operations]
        details = [transfer_details(envelope, op) for op in operations]
        if any(row is not None for row in details):
            transfers[digest.hex()] = details
        changes = [configuration_details(envelope, op) for op in operations]
        if any(row is not None for row in changes):
            configuration[digest.hex()] = changes
        hosts = [host_function_details(envelope, op) for op in operations]
        if any(row is not None for row in hosts):
            host_functions[digest.hex()] = hosts
            auth = [authorization_details(op) for op in operations]
            if any(row for row in auth):
                authorizations[digest.hex()] = auth
    return {
        **({"transaction_operations": types, "transaction_operation_accounts": accounts} if types else {}),
        **({"transaction_operation_transfers": transfers} if transfers else {}),
        **({"transaction_operation_configuration": configuration} if configuration else {}),
        **({"transaction_operation_host_functions": host_functions} if host_functions else {}),
        **({"transaction_operation_raw": raw} if raw else {}),
        **({"transaction_operation_authorizations": authorizations} if authorizations else {}),
    }
