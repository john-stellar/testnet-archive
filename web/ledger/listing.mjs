import {formatCloseTime} from "../search/search.mjs";

// Paginate validated local indexes; cursors belong to the current immutable file selection.
export function ledgerPage(indexes, cursor = null, limit = 50, matches = () => true) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
    throw new Error("Invalid ledger page size.");
  }
  // Each validated index is contiguous and ascending. Seek directly into
  // each source, then merge its descending stream without flattening all rows.
  // Source ordinal breaks ties for observations of the same reset and ledger.
  const positions = indexes.map((index, ordinal) => {
    const first = index.ledgers[0].sequence;
    let end = index.ledgers.length - 1;
    if (cursor) {
      if (index.reset_date > cursor.reset) return -1;
      if (index.reset_date === cursor.reset) {
        end = Math.min(end, cursor.sequence - first - (ordinal <= cursor.ordinal ? 1 : 0));
      }
    }
    return end;
  });
  const rows = [];
  let nextCursor = null;
  while (true) {
    let best = -1;
    for (let i = 0; i < indexes.length; i++) {
      if (positions[i] < 0) continue;
      if (best === -1 || indexes[i].reset_date > indexes[best].reset_date ||
          (indexes[i].reset_date === indexes[best].reset_date &&
           indexes[i].ledgers[positions[i]].sequence > indexes[best].ledgers[positions[best]].sequence)) {
        best = i;
      }
    }
    if (best === -1) return {rows, nextCursor: null};
    const index = indexes[best];
    const ledger = index.ledgers[positions[best]--];
    if (!matches(ledger)) continue;
    // The lookahead is not consumed by the continuation.
    if (rows.length === limit) return {rows, nextCursor};
    nextCursor = {reset: index.reset_date, sequence: ledger.sequence, ordinal: best};
    rows.push({
      reset: index.reset_date, sequence: ledger.sequence, transactions: ledger.transaction_hashes.length,
      closeTime: formatCloseTime(ledger.close_time), protocol: ledger.protocol_version ?? "Unknown",
      source: index.source_uri, digest: index.artifact_sha256, verification: "Not checked — index only"
    });
  }
}
