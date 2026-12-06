"""Preserve committed and diagnostic event positions from TransactionMeta XDR."""

from dataclasses import dataclass


@dataclass(frozen=True)
class OrderedEvent:
    event_index: int
    source: str
    source_index: int
    operation_index: int | None
    stage: int | None
    event_xdr: bytes


@dataclass(frozen=True)
class OrderedDiagnostic:
    diagnostic_index: int
    diagnostic_xdr: bytes


def ordered_events(meta):
    """Return separate committed and diagnostic streams in recorded order.

    Committed indexes are local to a transaction, not derived from payload
    hashes or database insertion IDs. Retain the original vector coordinates.
    """
    if meta.v in (0, 1, 2):
        return (), ()
    committed = []
    diagnostics = []

    def append(event, source, source_index, operation_index=None, stage=None):
        if int(event.type) not in (0, 1):
            raise ValueError("Non-committed event in committed event vector")
        committed.append(OrderedEvent(
            len(committed), source, source_index, operation_index, stage,
            event.to_xdr_bytes()))

    if meta.v == 3:
        soroban = meta.v3.soroban_meta
        if soroban is not None:
            for index, event in enumerate(soroban.events):
                append(event, "soroban", index)
            diagnostics = soroban.diagnostic_events
    elif meta.v == 4:
        arm = meta.v4
        stages = {0: [], 1: [], 2: []}
        for index, event in enumerate(arm.events):
            stage = int(event.stage)
            if stage not in stages:
                raise ValueError("Unsupported transaction event stage")
            stages[stage].append((index, event.event))

        def append_stage(stage):
            for index, event in stages[stage]:
                append(event, "transaction", index, stage=stage)

        append_stage(0)
        for operation_index, operation in enumerate(arm.operations):
            for index, event in enumerate(operation.events):
                append(event, "operation", index, operation_index=operation_index)
        append_stage(1)
        append_stage(2)
        diagnostics = arm.diagnostic_events
    else:
        raise ValueError("Unsupported TransactionMeta version")

    return tuple(committed), tuple(
        OrderedDiagnostic(index, event.to_xdr_bytes())
        for index, event in enumerate(diagnostics))
