import {accountLifecycle} from "./account-lifecycle.mjs";
import {validDate} from "./manifest.mjs";
import {addressField, parseQuery, indexesForReset, searchIndexes} from "./search.mjs";

export function accountDetailHref(reset, account) {
  let parsed;
  try {
    if (typeof account === "string") parsed = parseQuery(account);
  } catch { /* use the reference-specific error */ }
  if (!validDate(reset) || parsed?.address !== account || !/^[GM]/.test(account ?? "")) {
    throw new Error("Enter a valid reset date and Stellar G or M account address.");
  }
  return "account.html#reset=" + reset + "&account=" + account;
}

export function parseAccountDetail(fragment) {
  const match = /^#reset=(\d{4}-\d{2}-\d{2})&account=(G[A-Z2-7]{55}|M[A-Z2-7]{68})$/.exec(fragment);
  if (!match || match[0] !== fragment) throw new Error("Invalid account detail reference. Select a reset and account address.");
  const [,reset,account] = match;
  accountDetailHref(reset,account);
  return {reset,account};
}

// Match the exact indexed address kind; a muxed ID is not a separate balance
// account, and its references must not be inferred from its underlying G address.
export function accountRecord(indexes, reset, account) {
  accountDetailHref(reset,account);
  const selected = indexesForReset(indexes,reset);
  const field = addressField(account);
  let missingAddressMetadata = 0;
  for (const index of selected) {
    for (const ledger of index.ledgers) {
      if (!Object.hasOwn(ledger,field)) missingAddressMetadata++;
    }
  }
  const observations = selected.flatMap(index => {
    const ledgers = new Map(index.ledgers.map(ledger => [ledger.sequence,ledger]));
    return searchIndexes([index],account).map(row => ({
      ...row, lifecycle:accountLifecycle(ledgers.get(row.sequence),account)
    }));
  }).sort((a,b) => a.sequence - b.sequence);
  const missingLifecycleMetadata = account.startsWith("G") ? selected.reduce((total,index) =>
    total + index.ledgers.filter(ledger => !Object.hasOwn(ledger,"account_lifecycle")).length,0) : 0;
  return {reset,account,indexCount:selected.length,missingAddressMetadata,missingLifecycleMetadata,observations};
}
