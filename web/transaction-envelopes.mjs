const hashPattern = /^[a-f0-9]{64}$/;
const missing = "Unavailable in this index — regenerate from XDR";

function canonicalInteger(value, min, max) {
  return typeof value === "string" && value.length <= 20 &&
    /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= min && BigInt(value) <= max;
}

export function validateTransactionEnvelopes(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_envelopes")) return;
  const map = ledger.transaction_envelopes;
  const fail = () => { throw new Error("Invalid transaction envelope details in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map)) fail();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const account = value => typeof value === "string" && /^[GM]/.test(value) && validAddress(value);
  for (const [hash, row] of Object.entries(map)) {
    if (!hashPattern.test(hash) || counts.get(hash) !== 1 || !row ||
        typeof row !== "object" || Array.isArray(row)) fail();
    if (row.type === "v0" || row.type === "v1") {
      if (Object.keys(row).length !== 1) fail();
    } else if (row.type !== "fee-bump" || Object.keys(row).length !== 7 ||
        !account(row.fee_source) || !account(row.inner_source) ||
        typeof row.inner_hash !== "string" || !hashPattern.test(row.inner_hash) ||
        !canonicalInteger(row.inner_sequence, -(1n << 63n), (1n << 63n) - 1n) ||
        !canonicalInteger(row.inner_fee_bid_stroops, 0n, 4294967295n) ||
        !Number.isInteger(row.inner_operation_count) ||
        row.inner_operation_count < 0 || row.inner_operation_count > 100) fail();
  }
}

export function transactionEnvelopeObservation(ledger, hash) {
  return hash === null ? null : ledger.transaction_envelopes?.[hash] ?? null;
}

export function transactionEnvelopeDetails(row) {
  if (!row) return [["Envelope type", missing]];
  if (row.type !== "fee-bump") return [["Envelope type", "Transaction (" + row.type + ")"]];
  return [
    ["Envelope type", "Fee-bump"],
    ["Fee-bump fee source", row.fee_source],
    ["Inner transaction hash", row.inner_hash],
    ["Inner transaction source", row.inner_source],
    ["Inner transaction sequence", row.inner_sequence],
    ["Inner fee bid (stroops)", row.inner_fee_bid_stroops],
    ["Inner submitted operations", row.inner_operation_count],
    ["Inner transaction scope", "Wrapped transaction; not a separate application record"]
  ];
}
