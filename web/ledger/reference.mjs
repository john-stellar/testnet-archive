import {validDate} from "../manifest.mjs";
import {routeReset, routeInteger, routeFragment} from "../route-parameters.mjs";

export function ledgerDetailHref(reset, sequence) {
  try {
    routeReset(reset);
    if (typeof sequence !== "number") throw new Error("Invalid route integer.");
    routeInteger(sequence, 2);
  } catch {
    throw new Error("Invalid reset-qualified ledger reference.");
  }
  return "ledger.html#reset=" + reset + "&ledger=" + sequence;
}

// A sequence alone is not a permanent Testnet ledger identity.
export function resolveLedgerReference(indexes, sequence, reset = "") {
  try {
    if (!Array.isArray(indexes) || typeof reset !== "string" ||
        typeof sequence !== "number") throw new Error("Invalid ledger lookup.");
    routeInteger(sequence, 2);
    if (reset !== "") routeReset(reset);
  } catch {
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
  let reset, sequence;
  try {
    const values = routeFragment(fragment, ["reset", "ledger"]);
    reset = routeReset(values.reset);
    sequence = routeInteger(values.ledger, 2);
  } catch {
    throw new Error("Invalid ledger detail reference. Open a ledger from the explorer.");
  }
  return {reset, sequence};
}
