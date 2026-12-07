const maxRows = 100;
const scopes = new Map([
  ["fee_processing", "Fee processing"],
  ["transaction_before", "Transaction before"],
  ["operation", "Operation"],
  ["transaction_after", "Transaction after"],
  ["post_transaction_fee_processing", "Post-transaction fee processing"]
]);
const kinds = new Map([[0,"Created"],[1,"Updated"],[2,"Removed"],[4,"Restored"]]);
const types = ["Account","Trustline","Offer","Data","Claimable balance","Liquidity pool",
  "Contract data","Contract code","Config setting","TTL"];
const hashPattern = /^[a-f0-9]{64}$/;
const uint = value => Number.isSafeInteger(value) && value >= 0;

export function validateTransactionChanges(ledger) {
  if (!Object.hasOwn(ledger, "transaction_state_changes")) return;
  const map = ledger.transaction_state_changes;
  const fail = () => { throw new Error("Invalid transaction state changes in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map)) fail();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, detail] of Object.entries(map)) {
    if (!hashPattern.test(hash) || counts.get(hash) !== 1 || !detail ||
        !uint(detail.count) || !Array.isArray(detail.rows) ||
        detail.rows.length !== Math.min(detail.count, maxRows)) fail();
    let stream = -1, change = -1;
    for (const row of detail.rows) {
      if (!row || !scopes.has(row.scope) || !kinds.has(row.change_type) ||
          !uint(row.key_type) || row.key_type >= types.length ||
          !uint(row.stream_index) || !uint(row.change_index) ||
          (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null) ||
          row.stream_index < stream || (row.stream_index === stream && row.change_index <= change)) fail();
      if (Object.hasOwn(row, "key_xdr")) {
        if (Object.hasOwn(row, "key_sha256") || typeof row.key_xdr !== "string" ||
            row.key_xdr.length < 8 || row.key_xdr.length > 512 ||
            row.key_xdr.length % 8 !== 0 || !/^[a-f0-9]+$/.test(row.key_xdr) ||
            Number.parseInt(row.key_xdr.slice(0,8),16) !== row.key_type) fail();
      } else if (typeof row.key_sha256 !== "string" || !hashPattern.test(row.key_sha256)) fail();
      stream = row.stream_index;
      change = row.change_index;
    }
  }
}

export function transactionChangeDetails(detail) {
  if (!detail) return [["Recorded state mutations", "Unavailable in this index — regenerate from XDR"]];
  const rows = [["Recorded state mutations", detail.count]];
  for (const row of detail.rows) {
    const scope = scopes.get(row.scope) + (row.scope === "operation" ? " " + (row.operation_index + 1) : "");
    const label = scope + " · stream " + row.stream_index + ", change " + row.change_index;
    rows.push([label, kinds.get(row.change_type) + " " + types[row.key_type] +
      (row.key_xdr ? " · Ledger key XDR (hex): " + row.key_xdr :
        " · Oversized ledger key SHA-256: " + row.key_sha256)]);
  }
  if (detail.count > detail.rows.length) rows.push(["State mutation preview",
    "Showing " + detail.rows.length + " of " + detail.count + " recorded mutations; consult source XDR for the remainder."]);
  return rows;
}
