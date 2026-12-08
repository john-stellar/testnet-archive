import {routeReset, routeInteger, routeFragment} from "./route-parameters.mjs";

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
