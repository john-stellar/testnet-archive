// Preserve the envelope vector exactly, including repeated operation types.
export function validateTransactionOperations(ledger) {
  if (!Object.hasOwn(ledger, "transaction_operations")) return;
  const details = ledger.transaction_operations;
  const invalid = () => { throw new Error("Invalid transaction operations in search index."); };
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  const counts = new Map();
  for (const value of ledger.transaction_hashes) {
    const hash = value.toLowerCase();
    counts.set(hash, (counts.get(hash) ?? 0) + 1);
  }
  for (const [hash, operations] of Object.entries(details)) {
    if (counts.get(hash) !== 1 || !Array.isArray(operations) || operations.length > 100 ||
        operations.some(type => typeof type !== "string" || !/^[A-Z][A-Z0-9_]{0,63}$/.test(type))) invalid();
  }
}

export function transactionOperationDetails(operations) {
  const label = "Submitted operations (original order)";
  if (operations == null) return [[label, "Unavailable in this index — regenerate from XDR"]];
  return [[label, operations.length === 0 ? "None" : operations.length],
    ...operations.map((type, index) => ["Operation " + index + " (zero-based)", type])];
}
