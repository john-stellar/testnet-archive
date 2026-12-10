"""Extract original LedgerEntryChanges vectors and canonical keys from close metadata."""

from dataclasses import dataclass

from stellar_sdk import xdr

from ledger_order import ledger_protocol_version


@dataclass(frozen=True)
class LedgerChange:
    change_index: int
    change_type: int
    ledger_key_xdr: bytes
    change_xdr: bytes


@dataclass(frozen=True)
class LedgerChangeStream:
    stream_index: int
    scope: str
    transaction_index: int | None
    operation_index: int | None
    upgrade_index: int | None
    changes: tuple[LedgerChange, ...]


def ledger_key(entry):
    """Derive a canonical LedgerKey from the identity fields of any entry arm."""
    data = entry.data
    kind = data.type
    t = xdr.LedgerEntryType
    if kind == t.ACCOUNT:
        return xdr.LedgerKey(kind, account=xdr.LedgerKeyAccount(data.account.account_id))
    if kind == t.TRUSTLINE:
        e = data.trust_line
        return xdr.LedgerKey(kind, trust_line=xdr.LedgerKeyTrustLine(e.account_id, e.asset))
    if kind == t.OFFER:
        e = data.offer
        return xdr.LedgerKey(kind, offer=xdr.LedgerKeyOffer(e.seller_id, e.offer_id))
    if kind == t.DATA:
        e = data.data
        return xdr.LedgerKey(kind, data=xdr.LedgerKeyData(e.account_id, e.data_name))
    if kind == t.CLAIMABLE_BALANCE:
        return xdr.LedgerKey(kind, claimable_balance=xdr.LedgerKeyClaimableBalance(
            data.claimable_balance.balance_id))
    if kind == t.LIQUIDITY_POOL:
        return xdr.LedgerKey(kind, liquidity_pool=xdr.LedgerKeyLiquidityPool(
            data.liquidity_pool.liquidity_pool_id))
    if kind == t.CONTRACT_DATA:
        e = data.contract_data
        return xdr.LedgerKey(kind, contract_data=xdr.LedgerKeyContractData(
            e.contract, e.key, e.durability))
    if kind == t.CONTRACT_CODE:
        return xdr.LedgerKey(kind, contract_code=xdr.LedgerKeyContractCode(
            data.contract_code.hash))
    if kind == t.CONFIG_SETTING:
        return xdr.LedgerKey(kind, config_setting=xdr.LedgerKeyConfigSetting(
            data.config_setting.config_setting_id))
    if kind == t.TTL:
        return xdr.LedgerKey(kind, ttl=xdr.LedgerKeyTtl(data.ttl.key_hash))
    raise ValueError("Unsupported ledger entry type")


def _change(index, change):
    kind = int(change.type)
    if kind == 2:
        key = change.removed
    elif kind in (0, 1, 3, 4):
        entry = getattr(change, {0: "created", 1: "updated", 3: "state", 4: "restored"}[kind])
        key = ledger_key(entry)
    else:
        raise ValueError("Unsupported ledger entry change type")
    return LedgerChange(index, kind, key.to_xdr_bytes(), change.to_xdr_bytes())


def extract_ledger_changes(record):
    """Return observed vectors, including empty ones, in deterministic source order.

    Preserve prior-state images, repeated keys, and failed-transaction metadata.
    Stream order describes the archive projection, not global execution order.
    """
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    arm = getattr(record, f"v{record.v}")
    streams = []

    def append(scope, vector, tx=None, op=None, upgrade=None):
        streams.append(LedgerChangeStream(
            len(streams), scope, tx, op, upgrade,
            tuple(_change(i, c) for i, c in enumerate(vector.ledger_entry_changes))))

    for tx, processing in enumerate(arm.tx_processing):
        append("fee_processing", processing.fee_processing, tx=tx)
        meta = processing.tx_apply_processing
        if meta.v == 0:
            operations = meta.operations
        elif meta.v in (1, 2, 3, 4):
            body = getattr(meta, f"v{meta.v}")
            before = body.tx_changes if meta.v == 1 else body.tx_changes_before
            append("transaction_before", before, tx=tx)
            operations = body.operations
        else:
            raise ValueError("Unsupported TransactionMeta version")
        for op, operation in enumerate(operations):
            append("operation", operation.changes, tx=tx, op=op)
        if meta.v in (2, 3, 4):
            append("transaction_after", body.tx_changes_after, tx=tx)
        if record.v == 2:
            append("post_transaction_fee_processing", processing.post_tx_apply_fee_processing, tx=tx)

    for upgrade, processing in enumerate(arm.upgrades_processing):
        append("upgrade", processing.changes, upgrade=upgrade)

    return tuple(streams)


def read_ledger_changes(connection, reset_date, ledger_sequence):
    """Extract change vectors from one retained reset-qualified ledger.

    None denotes a missing ledger, whereas an empty tuple denotes no vectors.
    Reject noncanonical or mismatched stored metadata before projection.
    """
    row = connection.execute(
        "SELECT close_meta, protocol_version FROM ingested_ledgers "
        "WHERE reset_date = %s AND sequence = %s",
        (reset_date, ledger_sequence)).fetchone()
    if row is None:
        return None
    payload = bytes(row[0])
    try:
        record = xdr.LedgerCloseMeta.from_xdr_bytes(payload)
        if record.to_xdr_bytes() != payload:
            raise ValueError("Noncanonical stored ledger close metadata")
    except (ValueError, EOFError, OverflowError, TypeError, AssertionError) as exc:
        raise ValueError("Invalid stored ledger close metadata") from exc
    if record.v not in (0, 1, 2):
        raise ValueError("Unsupported LedgerCloseMeta version")
    if getattr(record, f"v{record.v}").ledger_header.header.ledger_seq.uint32 != ledger_sequence:
        raise ValueError("Stored ledger sequence does not match requested ledger")
    if ledger_protocol_version(record) != row[1]:
        raise ValueError("Stored protocol version does not match ledger header")
    return extract_ledger_changes(record)
