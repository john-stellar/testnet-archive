import {strictManifest, validDate} from "./manifest.mjs";

export const MAX_INDEX_BYTES = 32 * 1024 * 1024;
export const MAX_TOTAL_BYTES = 128 * 1024 * 1024;
const hashPattern = /^[0-9a-f]{64}$/i;
const maxLedger = 4294967295;

export function parseQuery(value) {
  const query = value.trim();
  if (hashPattern.test(query)) return {hash: query.toLowerCase()};
  if (/^[0-9]+$/.test(query)) {
    const sequence = Number(query);
    if (Number.isInteger(sequence) && sequence >= 2 && sequence <= maxLedger) return {sequence};
  }
  throw new Error("Enter a ledger sequence from 2 to 4294967295 or a 64-character hexadecimal transaction hash.");
}

export function validateIndex(index) {
  if (!index || index.schema !== "stellar-testnet-search-v1" ||
      !validDate(index.reset_date) || typeof index.artifact_sha256 !== "string" ||
      !hashPattern.test(index.artifact_sha256) || typeof index.source_uri !== "string" ||
      !index.source_uri.trim() || !Array.isArray(index.ledgers) || !index.ledgers.length) {
    throw new Error("Invalid search index metadata.");
  }
  let previous = null;
  for (const ledger of index.ledgers) {
    if (!ledger || !Number.isInteger(ledger.sequence) || ledger.sequence < 2 ||
        ledger.sequence > maxLedger || (previous !== null && ledger.sequence !== previous + 1) ||
        !Array.isArray(ledger.transaction_hashes) ||
        ledger.transaction_hashes.some(hash => typeof hash !== "string" || !hashPattern.test(hash))) {
      throw new Error("Invalid ledger or transaction hash in search index.");
    }
    previous = ledger.sequence;
  }
  return index;
}

export async function readIndex(file) {
  if (file.size > MAX_INDEX_BYTES) throw new Error("Search index exceeds 32 MiB.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Search index changed while reading.");
  return validateIndex(strictManifest(new TextDecoder("utf-8", {fatal:true}).decode(bytes)));
}

export function searchIndexes(indexes, query) {
  const parsed = parseQuery(query);
  const matches = [];
  for (const index of indexes) {
    for (const ledger of index.ledgers) {
      if (parsed.sequence === ledger.sequence ||
          (parsed.hash && ledger.transaction_hashes.some(hash => hash.toLowerCase() === parsed.hash))) {
        matches.push({
          reset: index.reset_date, sequence: ledger.sequence,
          hash: parsed.hash || "", transactions: ledger.transaction_hashes.length,
          source: index.source_uri, digest: index.artifact_sha256,
          verification: "Not checked — index only"
        });
      }
    }
  }
  return matches.sort((a, b) => a.reset.localeCompare(b.reset) || a.sequence - b.sequence);
}
