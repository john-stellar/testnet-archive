import {ledgerDetailHref, parseLedgerDetail} from "../ledger/ledger-reference.mjs";
import {routeHash, routeFragment} from "../route-parameters.mjs";

export function transactionDetailHref(reset, sequence, hash) {
  let normalized;
  try { normalized = routeHash(hash); }
  catch { throw new Error("Invalid transaction hash."); }
  return ledgerDetailHref(reset, sequence).replace("ledger.html", "transaction.html")
    + "&hash=" + normalized;
}

export function parseTransactionDetail(fragment) {
  let values, reset, sequence, hash;
  try {
    values = routeFragment(fragment, ["reset", "ledger", "hash"]);
    ({reset, sequence} = parseLedgerDetail("#reset=" + values.reset + "&ledger=" + values.ledger));
    hash = routeHash(values.hash);
  } catch {
    throw new Error("Invalid transaction detail reference. Open a transaction from the explorer.");
  }
  return {reset, sequence, hash};
}
