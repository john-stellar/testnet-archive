import {parseQuery} from "./search.mjs";

export function contractAddress(value) {
  try {
    const parsed = parseQuery(value);
    if (parsed.address?.startsWith("C")) return parsed.address;
  } catch { /* use the contract-specific error */ }
  throw new Error("Enter a valid Stellar C contract address.");
}

export function validateContractActivity(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_contract_addresses")) return;
  const map = ledger.transaction_contract_addresses;
  const invalid = () => { throw new Error("Invalid transaction contract references in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map) || !Array.isArray(ledger.contract_addresses)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses);
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, refs] of Object.entries(map)) {
    if (counts.get(hash) !== 1 || !Array.isArray(refs) || new Set(refs).size !== refs.length ||
        refs.some(ref => typeof ref !== "string" || !ref.startsWith("C") ||
          !validAddress(ref) || !addresses.has(ref))) invalid();
  }
}

function* sourceRows(index, ordinal, address, cursor) {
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
    if (!ledger.contract_addresses?.includes(address)) continue;
    const common = {reset:index.reset_date, sequence:ledger.sequence, ordinal,
      source:index.source_uri, digest:index.artifact_sha256};
    const resume = cursor && index.reset_date === cursor.reset &&
      ledger.sequence === cursor.sequence && ordinal === cursor.ordinal;
    const map = ledger.transaction_contract_addresses;
    if (!resume) yield {...common, position:-1, hash:null, result:null,
      kind:"Ledger reference", complete:ledger.transaction_hashes.length === Object.keys(map ?? {}).length};
    for (let position = resume ? cursor.position + 1 : 0; position < ledger.transaction_hashes.length; position++) {
      const hash = ledger.transaction_hashes[position].toLowerCase();
      if (!map?.[hash]?.includes(address)) continue;
      yield {...common, position, hash, kind:"Transaction reference",
        result:ledger.transaction_results?.[hash] ?? null};
    }
  }
}

export function contractActivityPage(indexes, value, cursor = null, limit = 50) {
  const address = contractAddress(value);
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) throw new Error("Invalid contract page size.");
  const streams = indexes.map((index, ordinal) => sourceRows(index, ordinal, address, cursor));
  const heads = streams.map(stream => stream.next().value);
  const rows = [];
  while (rows.length < limit) {
    let best = -1;
    for (let i = 0; i < heads.length; i++) {
      const row = heads[i], current = heads[best];
      if (row && (!current || row.reset > current.reset ||
          (row.reset === current.reset && row.sequence > current.sequence))) best = i;
    }
    if (best === -1) break;
    rows.push(heads[best]);
    heads[best] = streams[best].next().value;
  }
  const last = rows.at(-1);
  return {rows, nextCursor:last && heads.some(Boolean) ? {
    reset:last.reset, sequence:last.sequence, ordinal:last.ordinal, position:last.position
  } : null};
}

export function contractReferenceStatus(row) {
  if (!row.hash) return row.complete ? "Ledger-wide reference" : "Ledger-wide reference; transaction metadata incomplete";
  if (!row.result) return "Transaction outcome unavailable";
  const status = row.result.code === 0 || row.result.code === 1 ? "Successful transaction" :
    row.result.code < 0 ? "Failed transaction" : "Unknown transaction outcome";
  return status + " · " + row.result.name + " (" + row.result.code + ")";
}
