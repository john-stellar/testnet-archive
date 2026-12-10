const uint = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const scopes = new Set(["fee_processing","transaction_before","operation","transaction_after",
  "post_transaction_fee_processing","upgrade"]);

export function validateAccountLifecycle(ledger,validAddress) {
  if (!Object.hasOwn(ledger,"account_lifecycle")) return;
  const invalid = () => { throw new Error("Invalid account lifecycle in search index."); };
  if (!Array.isArray(ledger.account_lifecycle)) invalid();
  const addresses = new Set(ledger.account_addresses ?? []);
  let stream = -1, change = -1, identity = "";
  for (const row of ledger.account_lifecycle) {
    if (!row || typeof row !== "object" || Array.isArray(row) || Object.keys(row).length !== 8 ||
        typeof row.address !== "string" || !row.address.startsWith("G") ||
        !validAddress(row.address) || !addresses.has(row.address) ||
        !["created","removed"].includes(row.kind) || !scopes.has(row.scope) ||
        !uint(row.stream_index) || !uint(row.change_index) ||
        row.stream_index < stream || (row.stream_index === stream && row.change_index <= change) ||
        (row.scope === "upgrade" ? row.transaction_index !== null || !uint(row.upgrade_index) :
          !uint(row.transaction_index) || row.transaction_index >= ledger.transaction_hashes.length ||
          row.upgrade_index !== null) ||
        (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null)) invalid();
    const nextIdentity = JSON.stringify([row.scope,row.transaction_index,row.operation_index,row.upgrade_index]);
    if (row.stream_index === stream && nextIdentity !== identity) invalid();
    stream = row.stream_index;
    change = row.change_index;
    identity = nextIdentity;
  }
}

export function accountLifecycle(ledger,account) {
  if (account.startsWith("M") || !Array.isArray(ledger.account_lifecycle)) return null;
  return ledger.account_lifecycle.filter(row => row.address === account).map(row => ({
    ...row, transaction_hash: row.transaction_index === null ? null :
      ledger.transaction_hashes[row.transaction_index].toLowerCase()
  }));
}

export function accountLifecycleSummary(rows,account) {
  if (account.startsWith("M")) return "Not applicable — muxed addresses are not separate ledger accounts";
  if (rows === null) return "Lifecycle metadata unavailable — regenerate from XDR";
  if (!rows.length) return "No recorded account creation or removal";
  return rows.map(row => (row.kind === "created" ? "Account created" : "Account deleted (entry removed)") +
    " · " + row.scope + (row.operation_index === null ? "" : " " + row.operation_index) +
    (row.upgrade_index === null ? "" : " " + row.upgrade_index) +
    " · stream " + row.stream_index + ", change " + row.change_index +
    (row.transaction_hash === null ? "" : " · transaction " + row.transaction_index + ": " + row.transaction_hash)).join(" | ");
}
