const unavailable = "Unavailable in this index — regenerate from XDR";
const mutations = new Map([[0, "Created"], [1, "Updated"], [2, "Removed"], [4, "Restored"]]);
const entryTypes = new Set(["ACCOUNT", "TRUSTLINE", "OFFER", "DATA", "CLAIMABLE_BALANCE",
  "LIQUIDITY_POOL", "CONTRACT_DATA", "CONTRACT_CODE", "CONFIG_SETTING", "TTL"]);
const validCode = value => value && typeof value === "object" && !Array.isArray(value) &&
  Number.isInteger(value.code) && value.code >= -2147483648 && value.code <= 2147483647 &&
  typeof value.name === "string" && /^[A-Za-z][A-Za-z0-9_]{0,95}$/.test(value.name);

export function validateOperationResults(ledger) {
  if (!Object.hasOwn(ledger, "transaction_operation_results")) return;
  const details = ledger.transaction_operation_results;
  const invalid = () => { throw new Error("Invalid operation results in search index."); };
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  for (const [hash, rows] of Object.entries(details)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(rows) || rows.length !== types.length) invalid();
    for (const row of rows) {
      if (!row || !validCode(row.outer) || typeof row.applied !== "boolean" ||
          (row.outer.code === 0 ? !validCode(row.inner) : row.inner !== null) ||
          (row.applied && row.inner?.code !== 0) ||
          (!row.applied && row.effects !== null)) invalid();
      const transaction = ledger.transaction_results?.[hash];
      if (transaction && row.applied !==
          ((transaction.code === 0 || transaction.code === 1) && row.inner?.code === 0)) invalid();
      if (row.effects === null) continue;
      if (!Array.isArray(row.effects) || row.effects.length > mutations.size * entryTypes.size) invalid();
      const seen = new Set();
      for (const effect of row.effects) {
        if (!Array.isArray(effect) || effect.length !== 3 || !mutations.has(effect[0]) ||
            !entryTypes.has(effect[1]) || !Number.isSafeInteger(effect[2]) || effect[2] < 1) invalid();
        const key = effect[0] + ":" + effect[1];
        if (seen.has(key)) invalid();
        seen.add(key);
      }
    }
  }
}

export function operationResultSummary(row) {
  if (!row) return unavailable;
  const format = value => value.name + " (" + value.code + ")";
  const result = format(row.outer) + (row.inner ? " · " + format(row.inner) : "");
  if (!row.applied) {
    return result + (row.inner?.code === 0 ? " · Rolled back" : " · Operation failed or not executed") +
      " · No committed operation effects";
  }
  if (row.effects === null) return result + " · Applied · Operation metadata unavailable";
  return result + " · Applied · " + (row.effects.length
    ? row.effects.map(([kind, entry, count]) => mutations.get(kind) + " " + entry + ": " + count).join("; ")
    : "No recorded operation-local mutations");
}
