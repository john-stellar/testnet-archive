"""Generate typed activity associations from verified ledger-close XDR."""

from dataclasses import dataclass
from hashlib import sha256
import re
import struct

from stellar_sdk import Network, xdr

from ledger_order import ledger_protocol_version, ordered_transactions


@dataclass(frozen=True)
class References:
    accounts: tuple[bytes, ...]
    muxed_accounts: tuple[tuple[bytes, int], ...]
    assets: tuple[str, ...]
    contracts: tuple[bytes, ...]


@dataclass(frozen=True)
class TransactionActivity:
    transaction_index: int
    transaction_hash: bytes
    references: References


@dataclass(frozen=True)
class LedgerActivity:
    reset_date: object
    ledger_sequence: int
    references: References
    transactions: tuple[TransactionActivity, ...]


def _credit_key(code, issuer):
    code = code.rstrip(b"\x00")
    if not re.fullmatch(rb"[A-Za-z0-9]{1,12}", code):
        # Malformed submitted assets can occur in failed transactions.
        # They have no canonical archive_asset_key.
        return None
    return "credit:" + code.decode("ascii") + ":" + issuer.hex()


def collect_references(values, network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE):
    """Walk typed XDR only; opaque hashes, strings and bytes are not addresses."""
    accounts, muxed, assets, contracts = set(), set(), set(), set()

    def add_muxed(raw):
        key = raw[8:]
        accounts.add(key)
        muxed.add((key, int.from_bytes(raw[:8], "big")))

    def add_asset(value):
        raw = value.to_xdr_bytes()
        kind = int(value.type)
        if kind == 0:
            assets.add("native")
        elif kind in (1, 2):
            width = 4 if kind == 1 else 12
            key = _credit_key(raw[4:4 + width], raw[-32:])
            if key is not None:
                assets.add(key)
        elif kind == 3:
            pool = (sha256(raw[4:]).digest()
                    if type(value).__name__ == "ChangeTrustAsset" else raw[4:])
            assets.add("pool:" + pool.hex())

    pending = [values]
    while pending:
        value = pending.pop()
        if isinstance(value, (tuple, list)):
            pending.extend(value)
            continue
        if not type(value).__module__.startswith("stellar_sdk.xdr."):
            continue
        name = type(value).__name__
        if isinstance(value, xdr.PublicKey):
            accounts.add(value.ed25519.uint256)
        elif isinstance(value, xdr.MuxedAccount):
            if value.ed25519 is not None:
                accounts.add(value.ed25519.uint256)
            elif value.med25519 is not None:
                add_muxed(value.med25519.to_xdr_bytes())
        elif name == "TransactionV0":
            accounts.add(value.to_xdr_bytes()[:32])
        elif isinstance(value, xdr.SCAddress):
            kind = value.type.name
            if kind == "SC_ADDRESS_TYPE_CONTRACT":
                contracts.add(value.to_xdr_bytes()[-32:])
            elif kind == "SC_ADDRESS_TYPE_MUXED_ACCOUNT":
                add_muxed(value.to_xdr_bytes()[4:])
            elif kind == "SC_ADDRESS_TYPE_LIQUIDITY_POOL":
                assets.add("pool:" + value.to_xdr_bytes()[-32:].hex())
        elif name == "ContractID":
            contracts.add(value.to_xdr_bytes())
        elif name in ("Asset", "TrustLineAsset", "ChangeTrustAsset"):
            add_asset(value)
        elif name in ("LiquidityPoolEntry", "LedgerKeyLiquidityPool",
                      "LiquidityPoolDepositOp", "LiquidityPoolWithdrawOp"):
            # These fields are typed pool identifiers even in SDK versions
            # where PoolID is represented by the generic Hash class.
            assets.add("pool:" + value.liquidity_pool_id.to_xdr_bytes().hex())
        elif name == "ContractIDPreimage" and int(value.type) == 1:
            # An explicit asset preimage is evidence of a SAC association,
            # not proof the deployment succeeded or that other C IDs are tokens.
            tag = struct.pack(">i", int(xdr.EnvelopeType.ENVELOPE_TYPE_CONTRACT_ID))
            network_id = sha256(network_passphrase.encode("utf-8")).digest()
            contract = sha256(tag + network_id + value.to_xdr_bytes()).digest()
            contracts.add(contract)
            assets.add("contract:" + contract.hex())
        if hasattr(value, "__dict__"):
            pending.extend(vars(value).values())
    return References(tuple(sorted(accounts)), tuple(sorted(muxed)),
                      tuple(sorted(assets)), tuple(sorted(contracts)))


def _union_references(references):
    return References(*(tuple(sorted(set().union(*(getattr(row, field)
                                                  for row in references))))
                        for field in ("accounts", "muxed_accounts", "assets", "contracts")))


def generate_activity(record, reset_date, network_passphrase=Network.TESTNET_NETWORK_PASSPHRASE):
    """Qualify deduplicated references by reset, ledger, and apply position.

    Transaction envelopes are matched to processing metadata by verified
    signature-payload hash, never by transaction-set traversal position.
    References include submitted operations, fees, effects, and diagnostics,
    regardless of outcome. They are not evidence of successful execution.
    """
    transactions = ordered_transactions(record, network_passphrase)
    arm = getattr(record, f"v{record.v}")
    rows = tuple(TransactionActivity(
        tx.transaction_index, tx.transaction_hash,
        collect_references((xdr.TransactionEnvelope.from_xdr_bytes(tx.envelope_xdr),
                            arm.tx_processing[tx.transaction_index]), network_passphrase))
        for tx in transactions)
    # Exclude consensus/header signer keys; scan ledger-level metadata too,
    # including upgrades, evictions, and any ledger-wide events.
    ledger_values = [value for key, value in vars(arm).items()
                     if key != "ledger_header"]
    references = _union_references([collect_references(ledger_values, network_passphrase),
                                   *(row.references for row in rows)])
    return LedgerActivity(reset_date, arm.ledger_header.header.ledger_seq.uint32,
                          references, rows)


def read_activity(connection, reset_date, ledger_sequence):
    """Generate associations from an already ingested, reset-qualified ledger."""
    row = connection.execute(
        "SELECT close_meta, protocol_version FROM ingested_ledgers "
        "WHERE reset_date = %s AND sequence = %s",
        (reset_date, ledger_sequence)).fetchone()
    if row is None:
        return None
    payload = bytes(row[0])
    record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
    if record.to_xdr_bytes() != payload:
        raise ValueError("Noncanonical stored ledger close metadata")
    if ledger_protocol_version(record) != row[1]:
        raise ValueError("Stored protocol version does not match ledger header")
    if getattr(record, f"v{record.v}").ledger_header.header.ledger_seq.uint32 != ledger_sequence:
        raise ValueError("Stored ledger sequence does not match requested ledger")
    return generate_activity(record, reset_date)
