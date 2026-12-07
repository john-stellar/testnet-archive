// Merge descending ledger streams without flattening the transaction history.
// The cursor belongs to the same immutable selection, reset, and hash filter.
export function transactionPage(indexes, hash = "", cursor = null, limit = 50) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
    throw new Error("Invalid transaction page size.");
  }
  if (hash && !/^[0-9a-f]{64}$/i.test(hash)) {
    throw new Error("Enter a 64-character hexadecimal transaction hash.");
  }
  const filter = hash.toLowerCase();
  const positions = cursor
    ? cursor.map(position => ({...position}))
    : indexes.map(index => ({ledger: index.ledgers.length - 1, transaction: 0}));

  function seek(i) {
    const position = positions[i];
    while (position.ledger >= 0) {
      const hashes = indexes[i].ledgers[position.ledger].transaction_hashes;
      while (position.transaction < hashes.length) {
        if (!filter || hashes[position.transaction].toLowerCase() === filter) return;
        position.transaction++;
      }
      position.ledger--;
      position.transaction = 0;
    }
  }
  for (let i = 0; i < indexes.length; i++) seek(i);
  const rows = [];
  while (true) {
    let best = -1;
    for (let i = 0; i < indexes.length; i++) {
      if (positions[i].ledger < 0) continue;
      if (best === -1 || indexes[i].reset_date > indexes[best].reset_date ||
          (indexes[i].reset_date === indexes[best].reset_date &&
           indexes[i].ledgers[positions[i].ledger].sequence >
           indexes[best].ledgers[positions[best].ledger].sequence)) best = i;
    }
    if (best === -1) return {rows, nextCursor: null};
    if (rows.length === limit) return {rows, nextCursor: positions};
    const index = indexes[best], position = positions[best];
    const ledger = index.ledgers[position.ledger];
    rows.push({
      reset: index.reset_date, sequence: ledger.sequence,
      hash: ledger.transaction_hashes[position.transaction++].toLowerCase(),
      transactions: ledger.transaction_hashes.length,
      source: index.source_uri, digest: index.artifact_sha256,
      verification: "Not checked — index only"
    });
    seek(best);
  }
}
