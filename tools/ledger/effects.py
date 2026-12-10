"""Separate submitted operation records from recorded ledger mutations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class OperationAttempt:
    transaction_index: int
    operation_index: int
    transaction_hash: bytes
    operation_type: int
    operation_xdr: bytes
    result_code: int | None
    result_xdr: bytes | None
    transaction_succeeded: bool | None


@dataclass(frozen=True)
class EffectiveChange:
    stream_index: int
    change_index: int
    scope: str
    transaction_index: int | None
    operation_index: int | None
    upgrade_index: int | None
    change_type: int
    ledger_key_xdr: bytes
    change_xdr: bytes


# TransactionResult starts with int64 feeCharged, then the signed int32
# result discriminator: txSUCCESS (0), txFEE_BUMP_INNER_SUCCESS (1),
# or a negative failure code. The normalized writer must validate full XDR.
# A missing, too-short, or unrecognized positive result is unknown.
_TRANSACTION_SUCCESS = """CASE
    WHEN octet_length(t.result_xdr) < 16 THEN NULL
    WHEN substring(t.result_xdr FROM 9 FOR 4) IN (int4send(0), int4send(1))
        THEN TRUE
    WHEN get_byte(t.result_xdr, 8) >= 128 THEN FALSE
    ELSE NULL
END"""


def read_operation_attempts(connection, reset_date, ledger_sequence):
    """Return submitted operations, including failed and unexecuted ones.

    The transaction outcome is not an operation-level outcome: even an
    apparently successful operation result may have been rolled back.
    """
    rows = connection.execute(
        f"""SELECT o.transaction_index, o.operation_index, o.transaction_hash,
                   o.operation_type, o.operation_xdr, r.result_code,
                   r.result_xdr, {_TRANSACTION_SUCCESS}
            FROM archive_operations o
            LEFT JOIN archive_operation_results r
                USING (reset_date, ledger_sequence, transaction_index, operation_index)
            LEFT JOIN transaction_results t
                USING (reset_date, ledger_sequence, transaction_index)
            WHERE o.reset_date = %s AND o.ledger_sequence = %s
            ORDER BY o.transaction_index, o.operation_index""",
        (reset_date, ledger_sequence)).fetchall()
    return tuple(OperationAttempt(*row) for row in rows)


def read_effective_changes(connection, reset_date, ledger_sequence):
    """Return recorded mutations, not operation intent or prior-state images.

    Operation-scope effects require a successful enclosing transaction.
    Other scopes may contain committed fee, sequence, or upgrade changes
    independently of whether operations succeeded.
    """
    rows = connection.execute(
        f"""SELECT c.stream_index, c.change_index, s.scope, s.transaction_index,
                   s.operation_index, s.upgrade_index, c.change_type,
                   c.ledger_key_xdr, c.change_xdr
            FROM ledger_entry_changes c
            JOIN ledger_entry_change_streams s
                USING (reset_date, ledger_sequence, stream_index)
            LEFT JOIN transaction_results t
                USING (reset_date, ledger_sequence, transaction_index)
            WHERE c.reset_date = %s AND c.ledger_sequence = %s
                AND c.change_type IN (0, 1, 2, 4)
                AND (s.scope <> 'operation' OR ({_TRANSACTION_SUCCESS}) IS TRUE)
            ORDER BY c.stream_index, c.change_index""",
        (reset_date, ledger_sequence)).fetchall()
    return tuple(EffectiveChange(*row) for row in rows)
