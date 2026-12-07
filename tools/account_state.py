"""Reconstruct classic account-owned ledger entries at a reset-qualified close."""

from dataclasses import dataclass
from datetime import date
import struct

from stellar_sdk import xdr

from ledger_changes import extract_ledger_changes, ledger_key
from ledger_header_hash import validate_ledger_hash
from ledger_order import ledger_protocol_version, ordered_transactions


class AccountStateUnavailable(ValueError):
    """The evidence does not establish a complete account state."""


@dataclass(frozen=True)
class AccountBaseline:
    reset_date: str
    account_id: bytes
    sequence: int
    ledger_hash: bytes
    entries: tuple[bytes, ...]
    provenance: str


@dataclass(frozen=True)
class AccountState:
    reset_date: str
    account_id: bytes
    sequence: int
    ledger_hash: bytes
    entries: tuple[bytes, ...]
    anchor_sequence: int
    provenance: str

    @property
    def exists(self):
        return any(entry_key(raw).startswith(account_key(self.account_id))
                   for raw in self.entries)


def account_key(account_id):
    return struct.pack(">ii", 0, 0) + account_id


def owned_key(key, account_id):
    # ACCOUNT, TRUSTLINE, OFFER and DATA all start with the AccountID
    # discriminator and its 32-byte Ed25519 key after the entry discriminator.
    return (len(key) >= 40 and key[:4] in
            (bytes(4), struct.pack(">i", 1), struct.pack(">i", 2), struct.pack(">i", 3))
            and key[4:40] == account_key(account_id)[4:])


def entry_key(raw):
    entry = xdr.LedgerEntry.from_xdr_bytes(raw)
    if entry.to_xdr_bytes() != raw:
        raise AccountStateUnavailable("Noncanonical ledger entry")
    return ledger_key(entry).to_xdr_bytes()


def check_identity(reset_date, account_id, sequence):
    if (not isinstance(reset_date, str) or date.fromisoformat(reset_date).isoformat() != reset_date
            or not isinstance(account_id, bytes) or len(account_id) != 32
            or type(sequence) is not int or not 1 <= sequence <= 4294967295):
        raise ValueError("Invalid reset, account, or ledger identity")


def _baseline_entries(baseline):
    entries = {}
    for raw in baseline.entries:
        key = entry_key(raw)
        if not owned_key(key, baseline.account_id) or key in entries:
            raise AccountStateUnavailable("Foreign or duplicate baseline entry")
        entry = xdr.LedgerEntry.from_xdr_bytes(raw)
        if entry.last_modified_ledger_seq.uint32 > baseline.sequence:
            raise AccountStateUnavailable("Baseline contains a future entry")
        entries[key] = raw
    if entries and account_key(baseline.account_id) not in entries:
        raise AccountStateUnavailable("Baseline has subentries without an account")
    return entries


def _ordered_streams(record):
    # Source stream ordinals interleave phases per transaction. Fees are
    # charged before application; post-application fees and upgrades follow.
    transactions = ordered_transactions(record)
    streams = extract_ledger_changes(record)
    for phase in (("fee_processing",),
                  ("transaction_before", "operation", "transaction_after"),
                  ("post_transaction_fee_processing",), ("upgrade",)):
        for stream in streams:
            if stream.scope not in phase:
                continue
            if (stream.scope == "operation" and
                    not transactions[stream.transaction_index].successful):
                continue
            yield stream


def _replay(record, account_id, entries, known):
    for stream in _ordered_streams(record):
        for change in stream.changes:
            key = change.ledger_key_xdr
            if not owned_key(key, account_id):
                continue
            kind = change.change_type
            if not known:
                # An observed account creation establishes absence immediately
                # before it. An arbitrary update or STATE is not a full anchor.
                if kind != 0 or key != account_key(account_id):
                    raise AccountStateUnavailable("Account history starts before a complete anchor")
                known = True
            current = entries.get(key)
            original = xdr.LedgerEntryChange.from_xdr_bytes(change.change_xdr)
            if kind == 2:
                if current is None:
                    raise AccountStateUnavailable("Removal of unknown account entry")
                del entries[key]
                continue
            image = getattr(original, {0: "created", 1: "updated", 3: "state", 4: "restored"}[kind])
            raw = image.to_xdr_bytes()
            if kind == 3:
                if current != raw:
                    raise AccountStateUnavailable("Prior-state image disagrees with replay")
            elif kind == 0:
                if current is not None:
                    raise AccountStateUnavailable("Creation of an existing account entry")
                entries[key] = raw
            elif kind == 1:
                if current is None:
                    raise AccountStateUnavailable("Update of unknown account entry")
                entries[key] = raw
            else:
                # Classic account-owned entries are not Soroban-restorable.
                raise AccountStateUnavailable("Unexpected restored classic account entry")
    if known and entries and account_key(account_id) not in entries:
        raise AccountStateUnavailable("Account subentries remain without an account")
    return known


def reconstruct_account_state(reset_date, account_id, first_ledger, target_ledger,
                              records, *, baseline=None):
    """Replay complete canonical records, or raise rather than return partial state.

    Records are (sequence, binary close metadata, protocol version) in order,
    all from the named reset. A caller-supplied baseline must be independently
    trusted and contain every classic account-owned entry at its ledger close.
    Without one, the first relevant observation must be account creation.
    """
    check_identity(reset_date, account_id, first_ledger)
    check_identity(reset_date, account_id, target_ledger)
    if first_ledger < 2 or target_ledger < first_ledger - 1:
        raise ValueError("Invalid reconstruction range")
    entries, known, previous, anchor = {}, False, None, None
    provenance = "recorded account creation"
    if baseline is not None:
        check_identity(baseline.reset_date, baseline.account_id, baseline.sequence)
        if ((baseline.reset_date, baseline.account_id, baseline.sequence) !=
                (reset_date, account_id, first_ledger - 1)
                or not isinstance(baseline.ledger_hash, bytes)
                or len(baseline.ledger_hash) != 32
                or not isinstance(baseline.provenance, str) or not baseline.provenance.strip()):
            raise AccountStateUnavailable("Baseline identity, hash, or provenance is invalid")
        entries = _baseline_entries(baseline)
        known, previous, anchor = True, baseline.ledger_hash, baseline.sequence
        provenance = baseline.provenance

    expected = first_ledger
    for sequence, payload, protocol in records:
        if sequence != expected or sequence > target_ledger:
            raise AccountStateUnavailable("Missing, duplicated, or unordered ledger")
        raw = bytes(payload)
        try:
            record = xdr.LedgerCloseMeta.from_xdr_bytes(raw)
            verified = validate_ledger_hash(record)
            if (record.to_xdr_bytes() != raw or verified["ledger_sequence"] != sequence
                    or ledger_protocol_version(record) != protocol):
                raise ValueError("Stored ledger identity or encoding mismatch")
            header = getattr(record, f"v{record.v}").ledger_header.header
            if previous is not None and header.previous_ledger_hash.hash != previous:
                raise ValueError("Previous-ledger hash mismatch")
            known = _replay(record, account_id, entries, known)
        except (ValueError, EOFError, OverflowError, TypeError, AssertionError) as exc:
            raise AccountStateUnavailable(f"Ledger {sequence}: {exc}") from exc
        if known and anchor is None:
            anchor = sequence
        previous = bytes.fromhex(verified["ledger_hash"])
        expected += 1
    if expected != target_ledger + 1:
        raise AccountStateUnavailable("Missing ledger at end of requested range")
    if not known:
        raise AccountStateUnavailable("No complete account baseline or recorded creation")
    return AccountState(reset_date, account_id, target_ledger, previous,
                        tuple(entries[key] for key in sorted(entries)), anchor, provenance)


def read_account_state(connection, reset_date, account_id, first_ledger, target_ledger,
                       *, baseline=None):
    """Read reset-qualified retained close metadata in bounded ordered batches."""
    def records():
        for start in range(first_ledger, target_ledger + 1, 32):
            yield from connection.execute(
                "SELECT sequence, close_meta, protocol_version FROM ingested_ledgers "
                "WHERE reset_date = %s AND sequence BETWEEN %s AND %s ORDER BY sequence",
                (reset_date, start, min(start + 31, target_ledger)))

    return reconstruct_account_state(reset_date, account_id, first_ledger, target_ledger,
                                     records(), baseline=baseline)
