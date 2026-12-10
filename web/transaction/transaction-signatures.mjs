// Decorated signatures are recorded bytes, not verified account identities.
const invalid = () => { throw new Error("Invalid transaction signatures in search index."); };
const unavailable = "Unavailable in this index — regenerate from XDR";
const notice = "Signature hints are four-byte values that may collide. Signer identity, signature validity, and authorization are not established by this display.";

function hex(value, min, max) {
  return typeof value === "string" && value.length >= min && value.length <= max &&
    value.length % 2 === 0 && !/[^0-9a-f]/i.test(value);
}

function validateVector(vector) {
  // Each envelope has at most 20 DecoratedSignature entries.
  if (!Array.isArray(vector) || vector.length > 20 || vector.some(row =>
      !row || typeof row !== "object" || Array.isArray(row) ||
      !hex(row.hint, 8, 8) || !hex(row.signature, 0, 128))) invalid();
}

function validateDetails(details) {
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  validateVector(details.envelope);
  if (Object.hasOwn(details, "inner")) validateVector(details.inner);
}

export function validateTransactionSignatures(ledger) {
  if (!Object.hasOwn(ledger, "transaction_signatures")) return;
  const details = ledger.transaction_signatures;
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, value] of Object.entries(details)) {
    if (counts.get(hash) !== 1) invalid();
    validateDetails(value);
  }
}

export function transactionSignatureDetails(details) {
  if (details == null) return [["Envelope signatures", unavailable], ["Signature interpretation", notice]];
  validateDetails(details);
  const rows = [["Signature interpretation", notice]];
  function addVector(label, vector) {
    rows.push([label + " signatures", vector.length ? String(vector.length) : "None recorded"]);
    for (const [i, signature] of vector.entries()) {
      const prefix = label + " signature " + (i + 1);
      rows.push([prefix + " hint (hex)", signature.hint.toLowerCase()],
        [prefix + " bytes (hex)", signature.signature.toLowerCase() || "Empty (0 bytes)"]);
    }
  }
  const feeBump = Object.hasOwn(details, "inner");
  addVector(feeBump ? "Outer fee-bump envelope" : "Transaction envelope", details.envelope);
  if (feeBump) addVector("Inner transaction envelope", details.inner);
  return rows;
}
