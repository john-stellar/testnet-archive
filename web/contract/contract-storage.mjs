import {decodeInvocationResult} from "../invocation/invocation-results.mjs";

const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const uint = value => Number.isSafeInteger(value) && value >= 0 && value <= 4294967295;
const kinds = new Map([[0,"Created"],[1,"Updated"],[2,"Removed"],[4,"Restored"]]);
const scopes = new Set(["fee_processing","transaction_before","operation",
  "transaction_after","post_transaction_fee_processing"]);
const invalid = () => { throw new Error("Invalid contract storage changes in search index."); };

function valueText(raw) {
  if (typeof raw !== "string" || raw.length < 8 || raw.length % 8 ||
      /[^a-f0-9]/.test(raw)) invalid();
  if (raw.length > 1024) return "Oversized SCVal XDR: " + raw.length / 2 +
    " bytes; full XDR retained in local index";
  try { return decodeInvocationResult(raw); } catch { invalid(); }
}

export function validateContractStorage(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_contract_storage")) return;
  const map = ledger.transaction_contract_storage;
  if (!object(map)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses ?? []);
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key,(counts.get(key) ?? 0) + 1);
  }
  for (const [hash,rows] of Object.entries(map)) {
    if (counts.get(hash) !== 1 || !Array.isArray(rows)) invalid();
    let stream = -1, change = -1;
    for (const row of rows) {
      if (!object(row) || typeof row.address !== "string" || !row.address.startsWith("C") ||
          !validAddress(row.address) || !addresses.has(row.address) ||
          !scopes.has(row.scope) || !kinds.has(row.change_type) ||
          ![0,1].includes(row.durability) || !uint(row.stream_index) || !uint(row.change_index) ||
          (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null) ||
          row.stream_index < stream || (row.stream_index === stream && row.change_index <= change)) invalid();
      if (row.scope === "operation" && ![0,1].includes(ledger.transaction_results?.[hash]?.code)) invalid();
      valueText(row.key_xdr);
      if (row.change_type === 2) {
        if (row.value_xdr !== null) invalid();
      } else valueText(row.value_xdr);
      stream = row.stream_index;
      change = row.change_index;
    }
  }
}

export function contractStorage(ledger, hash, address) {
  const rows = ledger.transaction_contract_storage?.[hash];
  return Array.isArray(rows) ? rows.filter(row => row.address === address) : null;
}

export function contractStorageSummary(row) {
  if (!row.hash) return "—";
  if (!Array.isArray(row.storage)) return "Storage changes unavailable in this index — regenerate from XDR";
  if (!row.storage.length) return "No recorded storage changes for this contract";
  const lines = row.storage.slice(0,16).map(change =>
    kinds.get(change.change_type) + " " + ["temporary","persistent"][change.durability] +
    " · " + change.scope + (change.scope === "operation" ? " " + change.operation_index : "") +
    ", stream " + change.stream_index + ", change " + change.change_index +
    " · Key: " + valueText(change.key_xdr) +
    (change.value_xdr === null ? " · No new value (removed)" : " · Recorded value: " + valueText(change.value_xdr)));
  if (row.storage.length > 16) lines.push("Showing 16 of " + row.storage.length +
    " recorded storage changes; consult local index/source XDR");
  return lines.join(" | ");
}
