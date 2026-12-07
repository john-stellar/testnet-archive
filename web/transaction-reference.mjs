import {ledgerDetailHref, parseLedgerDetail} from "./ledger-reference.mjs";

export function transactionDetailHref(reset, sequence, hash) {
  if (typeof hash !== "string" || !/^[0-9a-f]{64}$/i.test(hash) || hash.length !== 64) {
    throw new Error("Invalid transaction hash.");
  }
  return ledgerDetailHref(reset, sequence).replace("ledger.html", "transaction.html")
    + "&hash=" + hash.toLowerCase();
}

export function parseTransactionDetail(fragment) {
  const match = /^(#reset=\d{4}-\d{2}-\d{2}&ledger=[1-9][0-9]{0,9})&hash=([0-9a-f]{64})$/i.exec(fragment);
  if (!match || match[0] !== fragment) {
    throw new Error("Invalid transaction detail reference. Open a transaction from the explorer.");
  }
  const {reset, sequence} = parseLedgerDetail(match[1]);
  return {reset, sequence, hash:match[2].toLowerCase()};
}
