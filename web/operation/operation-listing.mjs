// Validated indexes are contiguous by ledger sequence. Seek into each source
// and merge the streams lazily; do not flatten the entire operation history.
import {parseQuery} from "../search/search.mjs";
import {assetActivityFilter, matchesAssetActivity} from "../asset/asset-activity.mjs";

export function operationFilters(type = "", account = "") {
  type = type.trim().toUpperCase();
  account = account.trim();
  if (type && !/^[A-Z][A-Z0-9_]{0,63}$/.test(type)) {
    throw new Error("Enter an operation type such as PAYMENT or CREATE_ACCOUNT.");
  }
  if (account) {
    let parsed;
    try { parsed = parseQuery(account); } catch { /* report the account-specific error below */ }
    if (!parsed?.address || !/^[GM]/.test(parsed.address)) {
      throw new Error("Enter a valid Stellar G or M account address.");
    }
  }
  return {type, account};
}

function* sourceOperations(index, ordinal, cursor, filters) {
  const first = index.ledgers[0].sequence;
  let end = index.ledgers.length - 1;
  if (cursor) {
    if (index.reset_date > cursor.reset) return;
    if (index.reset_date === cursor.reset) {
      end = Math.min(end, cursor.sequence - first - (ordinal < cursor.ordinal ? 1 : 0));
    }
  }
  for (let i = end; i >= 0; i--) {
    const ledger = index.ledgers[i];
    const vectors = ledger.transaction_operations;
    if (!vectors || !Object.keys(vectors).length) continue;
    const resume = cursor && index.reset_date === cursor.reset &&
      ledger.sequence === cursor.sequence && ordinal === cursor.ordinal;
    for (let position = resume ? cursor.position : 0; position < ledger.transaction_hashes.length; position++) {
      const hash = ledger.transaction_hashes[position].toLowerCase();
      const operations = vectors[hash];
      if (!operations) continue;
      const start = resume && position === cursor.position ? cursor.operation + 1 : 0;
      for (let operation = start; operation < operations.length; operation++) {
        if (filters.type && operations[operation] !== filters.type) continue;
        const accounts = ledger.transaction_operation_accounts?.[hash]?.[operation];
        if (filters.account && !accounts?.includes(filters.account)) continue;
        const transfer = ledger.transaction_operation_transfers?.[hash]?.[operation] ?? null;
        const offer = ledger.transaction_operation_offers?.[hash]?.[operation] ?? null;
        if (!matchesAssetActivity(operations[operation], transfer, offer, filters.asset)) continue;
        yield {
          reset: index.reset_date, sequence: ledger.sequence, ordinal, position, operation,
          hash, type: operations[operation], protocolVersion: ledger.protocol_version ?? null,
          result: ledger.transaction_operation_results?.[hash]?.[operation] ?? null,
          offer,
          trustline: ledger.transaction_operation_trustlines?.[hash]?.[operation] ?? null,
          hostFunction: ledger.transaction_operation_host_functions?.[hash]?.[operation] ?? null,
          claimableBalance: ledger.transaction_operation_claimable_balances?.[hash]?.[operation] ?? null,
          rawOperation: ledger.transaction_operation_raw?.[hash]?.[operation] ?? null,
          source: index.source_uri, digest: index.artifact_sha256,
          configuration: ledger.transaction_operation_configuration?.[hash]?.[operation] ?? null,
          transfer
        };
      }
    }
  }
}

export function operationPage(indexes, cursor = null, limit = 50, filters = {}) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
    throw new Error("Invalid operation page size.");
  }
  const selection = {...operationFilters(filters.type, filters.account), asset:assetActivityFilter(filters.asset)};
  const streams = indexes.map((index, ordinal) => sourceOperations(index, ordinal, cursor, selection));
  const heads = streams.map(stream => stream.next().value);
  const rows = [];
  while (rows.length < limit) {
    let best = -1;
    for (let i = 0; i < heads.length; i++) {
      const row = heads[i];
      if (!row) continue;
      const current = heads[best];
      if (!current || row.reset > current.reset ||
          (row.reset === current.reset && row.sequence > current.sequence)) best = i;
    }
    if (best === -1) break;
    rows.push(heads[best]);
    heads[best] = streams[best].next().value;
  }
  const last = rows.at(-1);
  return {rows, nextCursor: last && heads.some(Boolean) ? {
    reset: last.reset, sequence: last.sequence, ordinal: last.ordinal,
    position: last.position, operation: last.operation
  } : null};
}
