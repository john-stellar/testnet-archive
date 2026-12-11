"""Reconstruct recorded contract data at a reset-qualified ledger close."""

from dataclasses import dataclass
from hashlib import sha256

from stellar_sdk import StrKey, xdr

from historical_fields import FieldState, HistoricalField
from ledger_chain import BatchChain
from ledger_changes import extract_ledger_changes
from ledger_order import ledger_protocol_version, ordered_transactions


@dataclass(frozen=True)
class ContractStateEntry:
    key_xdr: bytes
    entry_xdr: bytes
    last_recorded_ledger: int
    live_until_ledger: int | None
    liveness: str


@dataclass(frozen=True)
class ContractState:
    reset_date: object
    contract: str
    first_ledger: int
    ledger_sequence: int
    complete_history: bool
    entries: tuple[ContractStateEntry, ...]

    @property
    def live_state_complete(self):
        return self.complete_history and all(
            entry.liveness != "unknown" for entry in self.entries)


def _entry(change):
    original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
    return getattr(original, {0: "created", 1: "updated", 4: "restored"}[change.change_type])


def reconstruct_contract_state(records, reset_date, contract, first_ledger, ledger_sequence):
    """Replay a contiguous range of canonical close metadata, never across resets.

    Records must come from the specified reset. Starting after ledger 2 gives
    only observed keys, not an empty baseline. Missing ranges return unavailable.
    Expired values are last recorded values, not proof of archival availability.
    """
    owner = StrKey.decode_contract(contract)
    if StrKey.encode_contract(owner) != contract:
        raise ValueError("Noncanonical contract address")
    if not 2 <= first_ledger <= ledger_sequence <= 4294967295:
        raise ValueError("Invalid reconstruction ledger range")
    chain = BatchChain()
    entries, ttls = {}, {}
    expected = first_ledger
    for record in records:
        if record.v not in (0, 1, 2):
            return HistoricalField(FieldState.UNSUPPORTED)
        arm = getattr(record, f"v{record.v}")
        sequence = arm.ledger_header.header.ledger_seq.uint32
        if sequence < expected or sequence > ledger_sequence:
            raise ValueError("Unexpected reconstruction ledger sequence")
        if sequence != expected:
            return HistoricalField(FieldState.UNAVAILABLE)
        chain.add(record)
        expected += 1
        if record.v == 0 and ledger_protocol_version(record) >= 20:
            return HistoricalField(FieldState.UNSUPPORTED)
        transactions = ordered_transactions(record)
        # TTL mutations can occur before the corresponding data mutation.
        # Keep only the current ledger's TTL changes plus TTLs of observed keys.
        ledger_ttls, touched = {}, set()
        for stream in extract_ledger_changes(record):
            if stream.scope == "operation" and not transactions[stream.transaction_index].successful:
                continue
            for change in stream.changes:
                if change.change_type not in (0, 1, 2, 4):
                    continue
                raw = change.ledger_key_xdr
                key = xdr.LedgerKey.from_xdr_bytes(raw)
                if key.type == xdr.LedgerEntryType.TTL:
                    digest = key.ttl.key_hash.hash
                    ledger_ttls[digest] = (
                        None if change.change_type == 2
                        else _entry(change).data.ttl.live_until_ledger_seq.uint32)
                elif key.type == xdr.LedgerEntryType.CONTRACT_DATA:
                    data = key.contract_data
                    if (data.contract.type != xdr.SCAddressType.SC_ADDRESS_TYPE_CONTRACT
                            or data.contract.to_xdr_bytes()[-32:] != owner):
                        continue
                    touched.add(raw)
                    digest = sha256(raw).digest()
                    if change.change_type == 2:
                        entries.pop(raw, None)
                        ttls.pop(digest, None)
                    else:
                        if change.change_type in (0, 4):
                            ttls.pop(digest, None)
                        entries[raw] = (_entry(change).to_xdr_bytes(), sequence)
        # Evictions are not transaction changes. Do not guess ordering if
        # the same entry was also modified in this ledger.
        for key in getattr(arm, "evicted_keys", ()):
            raw = key.to_xdr_bytes()
            if raw in touched or (key.type == xdr.LedgerEntryType.TTL and
                                  key.ttl.key_hash.hash in ledger_ttls):
                if raw in touched or any(
                        sha256(item).digest() == key.ttl.key_hash.hash for item in touched):
                    return HistoricalField(FieldState.UNSUPPORTED)
            if key.type == xdr.LedgerEntryType.CONTRACT_DATA:
                entries.pop(raw, None)
                ttls.pop(sha256(raw).digest(), None)
            elif key.type == xdr.LedgerEntryType.TTL:
                ledger_ttls[key.ttl.key_hash.hash] = None
        known = {sha256(raw).digest() for raw in entries}
        ttls = {digest: ttl for digest, ttl in ttls.items() if digest in known}
        ttls.update((digest, ttl) for digest, ttl in ledger_ttls.items() if digest in known)
    if expected != ledger_sequence + 1:
        return HistoricalField(FieldState.UNAVAILABLE)
    result = []
    for raw, (entry, sequence) in sorted(entries.items()):
        ttl = ttls.get(sha256(raw).digest())
        liveness = "unknown" if ttl is None else "live" if ttl >= ledger_sequence else "expired"
        result.append(ContractStateEntry(raw, entry, sequence, ttl, liveness))
    return HistoricalField(FieldState.AVAILABLE, ContractState(
        reset_date, contract, first_ledger, ledger_sequence, first_ledger == 2, tuple(result)))


def read_contract_state(connection, reset_date, contract, ledger_sequence, *, first_ledger=2):
    """Replay a fixed range, or the latest contiguous suffix with first_ledger=None."""
    if not 2 <= ledger_sequence <= 4294967295 or (
            first_ledger is not None and not 2 <= first_ledger <= ledger_sequence):
        raise ValueError("Invalid reconstruction ledger range")

    if first_ledger is None:
        if StrKey.encode_contract(StrKey.decode_contract(contract)) != contract:
            raise ValueError("Noncanonical contract address")
        # Choose coverage and fetch metadata in one statement so a concurrent
        # import cannot change the selected range halfway through selection.
        # Once a descending sequence skips a ledger, its rank cannot match
        # the expected sequence again (reset_date, sequence is unique).
        rows = iter(connection.execute(
            "WITH ranked AS (SELECT sequence, ROW_NUMBER() OVER "
            "(ORDER BY sequence DESC) AS position FROM ingested_ledgers "
            "WHERE reset_date = %s AND sequence BETWEEN 2 AND %s) "
            "SELECT l.sequence, l.close_meta, l.protocol_version FROM ranked r "
            "JOIN ingested_ledgers l ON l.reset_date = %s AND l.sequence = r.sequence "
            "WHERE r.sequence = %s - r.position + 1 ORDER BY l.sequence",
            (reset_date, ledger_sequence, reset_date, ledger_sequence)))
        first_row = next(rows, None)
        if first_row is None:
            return HistoricalField(FieldState.UNAVAILABLE)
        first_ledger = first_row[0]

        def selected_rows():
            yield first_row
            yield from rows
    else:
        def selected_rows():
            yield from connection.execute(
                "SELECT sequence, close_meta, protocol_version FROM ingested_ledgers "
                "WHERE reset_date = %s AND sequence BETWEEN %s AND %s ORDER BY sequence",
                (reset_date, first_ledger, ledger_sequence))

    def records():
        for sequence, payload, protocol in selected_rows():
            payload = bytes(payload)
            record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
            if record.to_xdr_bytes() != payload:
                raise ValueError("Noncanonical stored ledger close metadata")
            if getattr(record, f"v{record.v}").ledger_header.header.ledger_seq.uint32 != sequence:
                raise ValueError("Stored ledger sequence does not match requested ledger")
            if ledger_protocol_version(record) != protocol:
                raise ValueError("Stored protocol version does not match ledger header")
            yield record

    return reconstruct_contract_state(records(), reset_date, contract, first_ledger, ledger_sequence)
