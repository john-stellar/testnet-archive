const fields = [
  ["envelope_xdr", "Transaction envelope XDR (Base64)"],
  ["result_xdr", "Transaction result XDR (Base64)"],
  ["metadata_xdr", "Transaction metadata XDR (Base64)"]
];
const hashPattern = /^[a-f0-9]{64}$/;
const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
const missing = "Unavailable in this index — regenerate from XDR";

// Check canonical Base64 and XDR word alignment without allocating decoded bytes.
// This validates the transport shape, not the underlying XDR types or provenance.
export function validXdr(value) {
  if (typeof value !== "string" || !value.length || value.length % 4) return false;
  const padding = value.endsWith("==") ? 2 : value.endsWith("=") ? 1 : 0;
  const end = value.length - padding;
  if ((value.length / 4 * 3 - padding) % 4) return false;
  if (/[^A-Za-z0-9+/]/.test(value.slice(0, end))) return false;
  const last = alphabet.indexOf(value[end - 1]);
  return padding === 0 || (padding === 1 ? (last & 3) === 0 : (last & 15) === 0);
}

export function validateTransactionXdr(ledger) {
  if (!Object.hasOwn(ledger, "transaction_xdr")) return;
  const map = ledger.transaction_xdr;
  const fail = () => { throw new Error("Invalid transaction XDR in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map)) fail();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, row] of Object.entries(map)) {
    if (!hashPattern.test(hash) || counts.get(hash) !== 1 || !row ||
        typeof row !== "object" || Array.isArray(row) || Object.keys(row).length !== fields.length ||
        !(row.envelope_xdr === null || validXdr(row.envelope_xdr)) ||
        !validXdr(row.result_xdr) || !validXdr(row.metadata_xdr)) fail();
  }
}

export function transactionXdrDetails(row) {
  return fields.map(([field, label]) => [label, row?.[field] ?? missing]);
}
