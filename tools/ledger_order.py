"""Project reset-qualified ledger transactions and operations in recorded order."""

from dataclasses import dataclass
from hashlib import sha256
import struct

from stellar_sdk import Network, xdr

from event_order import OrderedDiagnostic, OrderedEvent, ordered_events
from monetary_values import base_units_string, xdr_integer


@dataclass(frozen=True)
class OrderedOperation:
    operation_index: int
    operation_xdr: bytes
    protocol_version: int


@dataclass(frozen=True)
class OrderedTransaction:
    transaction_index: int
    transaction_hash: bytes
    envelope_xdr: bytes
    result_xdr: bytes
    operations: tuple[OrderedOperation, ...]
    protocol_version: int
    events: tuple[OrderedEvent, ...] = ()
    diagnostics: tuple[OrderedDiagnostic, ...] = ()

    @property
    def result_code(self) -> xdr.TransactionResultCode:
        """The outer transaction result code, including fee-bump outcomes."""
        return xdr.TransactionResult.from_xdr_bytes(self.result_xdr).result.code

    @property
    def successful(self) -> bool:
        """Only the two protocol success codes denote successful application."""
        return self.result_code in (
            xdr.TransactionResultCode.txSUCCESS,
            xdr.TransactionResultCode.txFEE_BUMP_INNER_SUCCESS,
        )

    @property
    def fee_bid_stroops(self):
        """Exact outer-envelope fee bid, including fee-bump envelopes."""
        return envelope_fee_bid(xdr.TransactionEnvelope.from_xdr_bytes(self.envelope_xdr))

    @property
    def fee_charged_stroops(self):
        """Exact charged fee from the transaction result, not its bid."""
        result = xdr.TransactionResult.from_xdr_bytes(self.result_xdr)
        return xdr_integer(result.fee_charged)

    def fee_amounts_json(self):
        """Return browser-safe base-unit strings, not JSON numbers."""
        return {
            "fee_bid_stroops": base_units_string(self.fee_bid_stroops),
            "fee_charged_stroops": base_units_string(self.fee_charged_stroops),
        }


def envelope_fee_bid(envelope):
    """Read the exact outer-envelope fee, including legacy and fee-bump arms."""
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        fee = envelope.v0.tx.fee
    elif envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        fee = envelope.v1.tx.fee
    elif envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        fee = envelope.fee_bump.tx.fee
    else:
        raise ValueError("Unsupported transaction envelope")
    return xdr_integer(fee)


def envelope_hash(envelope, network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE):
    """Hash the signature payload, not the signed envelope or inner fee-bump tx."""
    kind = envelope.type
    if kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        # A legacy ed25519 source becomes a discriminated MuxedAccount in
        # the signature payload; the tagged transaction arm is always TX.
        payload = struct.pack(">ii", 2, 0) + envelope.v0.tx.to_xdr_bytes()
    elif kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        payload = struct.pack(">i", 2) + envelope.v1.tx.to_xdr_bytes()
    elif kind == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        payload = struct.pack(">i", 5) + envelope.fee_bump.tx.to_xdr_bytes()
    else:
        raise ValueError("Unsupported transaction envelope")
    return sha256(sha256(network_passphrase.encode("utf-8")).digest() + payload).digest()


def _envelopes(record, arm):
    """Collect envelopes only; transaction-set traversal is not apply order."""
    if record.v == 0:
        yield from arm.tx_set.txs
        return
    if arm.tx_set.v != 1:
        raise ValueError("Unsupported generalized transaction set")
    for phase in arm.tx_set.v1_tx_set.phases:
        if phase.v == 0:
            for component in phase.v0_components:
                yield from component.txs_maybe_discounted_fee.txs
        elif phase.v == 1:
            for stage in phase.parallel_txs_component.execution_stages:
                for cluster in stage.parallel_tx_execution_stage:
                    yield from cluster.dependent_tx_cluster
        else:
            raise ValueError("Unsupported transaction phase")


def transaction_fee_rows(record):
    """Project fees in processing order, with no positional envelope assumptions.

    A missing or ambiguous envelope leaves its bid unknown. The processing
    result still supplies its own charged fee. No claim of authenticity is made.
    """
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    arm = getattr(record, f"v{record.v}")
    bids = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope)
        bids[digest] = None if digest in bids else base_units_string(envelope_fee_bid(envelope))
    return [{
        "fee_bid_stroops": bids.get(tx.result.transaction_hash.hash),
        "fee_charged_stroops": base_units_string(xdr_integer(tx.result.result.fee_charged)),
    } for tx in arm.tx_processing]


def _operations(envelope):
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_V0:
        return envelope.v0.tx.operations
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX:
        return envelope.v1.tx.operations
    if envelope.type == xdr.EnvelopeType.ENVELOPE_TYPE_TX_FEE_BUMP:
        return envelope.fee_bump.tx.inner_tx.v1.tx.operations
    raise ValueError("Unsupported transaction envelope")


def ledger_protocol_version(record):
    """Read the ledger's uint32 protocol version, not the metadata union tag."""
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    return getattr(record, f"v{record.v}").ledger_header.header.ledger_version.uint32


def ordered_transactions(record, network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE):
    """Return complete zero-based positions; reject ambiguous or missing pairs."""
    protocol_version = ledger_protocol_version(record)
    arm = getattr(record, f"v{record.v}")
    envelopes = {}
    for envelope in _envelopes(record, arm):
        digest = envelope_hash(envelope, network_passphrase)
        if digest in envelopes:
            raise ValueError("Duplicate transaction envelope hash")
        envelopes[digest] = envelope

    ordered = []
    for index, processing in enumerate(arm.tx_processing):
        pair = processing.result
        digest = pair.transaction_hash.hash
        envelope = envelopes.pop(digest, None)
        if envelope is None:
            raise ValueError("Missing or duplicate transaction processing hash")
        operations = tuple(
            OrderedOperation(position, operation.to_xdr_bytes(), protocol_version)
            for position, operation in enumerate(_operations(envelope))
        )
        events, diagnostics = ordered_events(processing.tx_apply_processing)
        ordered.append(OrderedTransaction(index, digest, envelope.to_xdr_bytes(),
                                          pair.result.to_xdr_bytes(), operations,
                                          protocol_version, events, diagnostics))
    if envelopes:
        raise ValueError("Transaction envelopes without processing results")
    return tuple(ordered)


def read_ordered_transactions(connection, reset_date, ledger_sequence):
    """Read a single ingested Testnet ledger without conflating reset histories.

    Return None for a missing ledger and an empty tuple for an empty ledger.
    Transaction and operation positions are local to the requested identity.
    """
    row = connection.execute(
        "SELECT close_meta, protocol_version FROM ingested_ledgers WHERE reset_date = %s AND sequence = %s",
        (reset_date, ledger_sequence)).fetchone()
    if row is None:
        return None
    payload = bytes(row[0])
    record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
    if record.to_xdr_bytes() != payload:
        raise ValueError("Noncanonical stored ledger close metadata")
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    if getattr(record, f"v{record.v}").ledger_header.header.ledger_seq.uint32 != ledger_sequence:
        raise ValueError("Stored ledger sequence does not match requested ledger")
    if ledger_protocol_version(record) != row[1]:
        raise ValueError("Stored protocol version does not match ledger header")
    return ordered_transactions(record)
