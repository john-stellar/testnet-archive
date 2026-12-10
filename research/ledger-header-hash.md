# Individual ledger-header hash verification

Install the pinned dependencies with `python3 -m pip install -r requirements.txt`.

For a single binary XDR LedgerHeaderHistoryEntry (for example, decoded from the base64 headerXdr returned by Stellar RPC), run:

    python3 tools/ledger/ledger_header_hash.py header.xdr

For an individual binary LedgerCloseMeta record extracted from an archive batch:

    python3 tools/ledger/ledger_header_hash.py ledger.xdr --metadata

The verifier hashes the canonical XDR serialization of the LedgerHeader alone and compares its SHA-256 digest with the history entry's recorded hash. It reports the ledger sequence and calculated hash or fails with a nonzero exit status. It accepts metadata versions 0, 1, and 2 and rejects trailing bytes and noncanonical encodings. The default file limit is 128 MiB; adjust it with --max-bytes as necessary.

Batch decoders can call validate_ledger_hash(meta) for each decoded record without re-decoding the record. This check does not validate previous-ledger linkage, transaction results, reset identity, or consensus authenticity: a matching digest is internal consistency, not an independent network anchor. PostgreSQL batch ingestion calls this verifier before storing each ledger, rolling back the batch on a mismatch. The standalone sequence-only verifier retains its narrower scope.
