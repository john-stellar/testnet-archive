#!/usr/bin/env python3
"""Compare reconstructed search records with a retained publication snapshot."""

import argparse
import datetime as dt
import json
from pathlib import Path
import re

SCHEMA = "stellar-testnet-search-v1"
REQUIRED = ("ledger_hash", "previous_ledger_hash")
OPTIONAL = ("tx_set_hash", "tx_set_result_hash")


def digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected a canonical 32-byte hexadecimal hash")
    return value


def records(root):
    """Read reset-qualified identities and recorded hashes, not provenance."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"not an index directory: {root}")
    result = {}
    for path in sorted(root.rglob("*.search.json")):
        try:
            index = json.loads(path.read_text(encoding="utf-8"))
            if index["schema"] != SCHEMA:
                raise ValueError("unsupported index schema")
            reset = index["reset_date"]
            if not isinstance(reset, str) or dt.date.fromisoformat(reset).isoformat() != reset:
                raise ValueError("invalid reset date")
            ledgers = index["ledgers"]
            if not isinstance(ledgers, list) or not ledgers:
                raise ValueError("empty or invalid ledger vector")
            for ledger in ledgers:
                seq = ledger["sequence"]
                if type(seq) is not int or not 2 <= seq <= 2**32 - 1:
                    raise ValueError("invalid ledger sequence")
                key = (reset, seq)
                hashes = {name: digest(ledger[name]) for name in REQUIRED}
                hashes.update({name: digest(ledger[name]) for name in OPTIONAL
                               if name in ledger})
                transactions = ledger["transaction_hashes"]
                if not isinstance(transactions, list):
                    raise ValueError("invalid transaction hash vector")
                hashes["transaction_hashes"] = tuple(map(digest, transactions))
                if key in result:
                    previous = result[key]
                    if any(previous[name] != value for name, value in hashes.items()
                           if name in previous):
                        raise ValueError(f"conflicting observations for {reset}/{seq}")
                    previous.update(hashes)
                else:
                    result[key] = hashes
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
    if not result:
        raise ValueError(f"no ledger records found in {root}")
    return result


def verify(published, reconstructed):
    """Require identical coverage and every previously published hash."""
    published, reconstructed = Path(published).resolve(), Path(reconstructed).resolve()
    if (published == reconstructed or published in reconstructed.parents
            or reconstructed in published.parents):
        raise ValueError("publication and reconstruction must be separate directories")
    expected, actual = records(published), records(reconstructed)
    for key in sorted(expected.keys() - actual.keys()):
        raise ValueError(f"missing reconstructed ledger {key[0]}/{key[1]}")
    for key in sorted(actual.keys() - expected.keys()):
        raise ValueError(f"unexpected reconstructed ledger {key[0]}/{key[1]}")
    for key, hashes in sorted(expected.items()):
        for name, value in hashes.items():
            if actual[key].get(name) != value:
                raise ValueError(f"{key[0]}/{key[1]}: {name} mismatch or unavailable")
    return {"ledger_count": len(expected),
            "reset_count": len({reset for reset, _ in expected}),
            "scope": "Recorded publication identity and hash agreement; not consensus authentication."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("published", type=Path, help="Trusted prior publication index directory")
    parser.add_argument("reconstructed", type=Path, help="Fresh reconstructed index directory")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(args.published, args.reconstructed)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
