"""Verify decoded ledger hash links and compare adjacent batches within one reset."""

from ledger_header_hash import validate_ledger_hash


class BatchChain:
    """Retain only the two boundary hashes and sequence numbers of a checked batch."""

    def __init__(self):
        self.first = None
        self.last = None
        self.first_previous = None
        self.last_hash = None

    def add(self, record):
        verified = validate_ledger_hash(record)
        sequence = verified["ledger_sequence"]
        digest = verified["ledger_hash"]
        header = getattr(record, f"v{record.v}").ledger_header.header
        previous = header.previous_ledger_hash.hash.hex()
        if self.last is None:
            self.first = sequence
            self.first_previous = previous
        else:
            if sequence != self.last + 1:
                raise ValueError(f"ledger {sequence}: nonconsecutive sequence after {self.last}")
            if previous != self.last_hash:
                raise ValueError(f"ledger {sequence}: previous-ledger hash mismatch after {self.last}")
        self.last = sequence
        self.last_hash = digest


def compare_batches(batches):
    """Report boundary evidence; never compare across missing ledgers or overlaps."""
    ordered = sorted(batches, key=lambda batch: (batch.first, batch.last))
    links = []
    if not ordered:
        return links
    left = ordered[0]
    for right in ordered[1:]:
        link = {"from_ledger": left.last, "to_ledger": right.first}
        if right.first <= left.last:
            link["status"] = "overlap"
            links.append(link)
            # Keep the furthest extent so a nested duplicate cannot invent a gap.
            if right.last > left.last:
                left = right
            continue
        if right.first != left.last + 1:
            link.update(status="gap", missing_range=[left.last + 1, right.first - 1])
        else:
            link.update(status="match" if left.last_hash == right.first_previous else "mismatch",
                        expected_previous_hash=left.last_hash,
                        actual_previous_hash=right.first_previous)
        links.append(link)
        left = right
    return links
