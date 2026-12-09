import {validDate} from "./manifest.mjs";

export function ledgerDetailHref(reset, sequence) {
  if (!validDate(reset) || !Number.isInteger(sequence) || sequence < 2 || sequence > 4294967295) {
    throw new Error("Invalid reset-qualified ledger reference.");
  }
  return "ledger.html#reset=" + reset + "&ledger=" + sequence;
}

// A sequence alone is not a permanent Testnet ledger identity.
export function resolveLedgerReference(indexes, sequence, reset = "") {
  if (!Number.isInteger(sequence) || sequence < 2 || sequence > 4294967295 ||
      !Array.isArray(indexes) || typeof reset !== "string" ||
      (reset !== "" && !validDate(reset))) {
    throw new Error("Invalid reset-qualified ledger reference.");
  }
  const candidates = [...new Set(indexes.filter(index =>
    (reset === "" || index.reset_date === reset) &&
    Array.isArray(index.ledgers) && index.ledgers.some(ledger => ledger.sequence === sequence)
  ).map(index => index.reset_date))].sort();
  if (candidates.length === 0) return {status: "unavailable", candidates: []};
  if (candidates.length > 1) return {status: "ambiguous", candidates};
  return {status: "resolved", reset: candidates[0], sequence,
    href: ledgerDetailHref(candidates[0], sequence)};
}

export function parseLedgerDetail(fragment) {
  const match = /^#reset=(\d{4}-\d{2}-\d{2})&ledger=([1-9][0-9]{0,9})$/.exec(fragment);
  if (!match || match[0] !== fragment) throw new Error("Invalid ledger detail reference. Open a ledger from the explorer.");
  const reset = match[1], sequence = Number(match[2]);
  ledgerDetailHref(reset, sequence);
  return {reset, sequence};
}
