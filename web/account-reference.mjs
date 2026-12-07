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
  const indexed = new Set(), searchable = new Set();
  let first = Infinity, last = 0;
  for (const index of selected) {
    for (const ledger of index.ledgers) {
      indexed.add(ledger.sequence);
      first = Math.min(first,ledger.sequence);
      last = Math.max(last,ledger.sequence);
      if (Object.hasOwn(ledger,field)) searchable.add(ledger.sequence);
      else missingAddressMetadata++;
    }
  }
  // Overlapping indexes can supply metadata missing from another observation.
  // A contiguous selection still cannot establish coverage of the entire reset.
  const coverage = {
    status: searchable.size ? "partial" : "unavailable",
    first: indexed.size ? first : null,
    last: indexed.size ? last : null,
    indexedLedgers: indexed.size,
    searchableLedgers: searchable.size,
    missingLedgers: indexed.size - searchable.size,
    gaps: indexed.size ? last - first + 1 - indexed.size : 0
  };
  const observations = selected.flatMap(index => {
    const ledgers = new Map(index.ledgers.map(ledger => [ledger.sequence,ledger]));
    return searchIndexes([index],account).map(row => ({
      ...row, lifecycle:accountLifecycle(ledgers.get(row.sequence),account)
    }));
  }).sort((a,b) => a.sequence - b.sequence);
  const missingLifecycleMetadata = account.startsWith("G") ? selected.reduce((total,index) =>
    total + index.ledgers.filter(ledger => !Object.hasOwn(ledger,"account_lifecycle")).length,0) : 0;
  return {reset,account,indexCount:selected.length,missingAddressMetadata,coverage,
    missingLifecycleMetadata,observations};
}

export function accountCoverageMessage(coverage) {
  if (!coverage.indexedLedgers) return "History unavailable — no indexes for this reset.";
  const scope = coverage.searchableLedgers + " of " + coverage.indexedLedgers +
    " distinct indexed ledgers have address metadata (selected range " +
    coverage.first + "–" + coverage.last + ").";
  const gaps = coverage.gaps ? " " + coverage.gaps +
    " ledger(s) within that range are absent from the selection." : "";
  const missing = coverage.missingLedgers ? " " + coverage.missingLedgers +
    " indexed ledger(s) have no address metadata in any selected observation." : "";
  return (coverage.status === "unavailable" ? "History unavailable — " : "Partial history — ") +
    scope + gaps + missing + " Coverage outside the selection and complete reset history are not established.";
}

// Only uniquely matched transaction metadata establishes an account reference.
// Keep separate archive observations and report absent/partial mapping coverage.
export function accountTransactions(indexes, reset, account) {
  accountDetailHref(reset,account);
  const selected = indexesForReset(indexes,reset);
  const field = "transaction_" + addressField(account);
  const observations = [];
  let missingTransactionMetadata = 0;
  for (const index of selected) {
    for (const ledger of index.ledgers) {
      const map = ledger[field];
      for (const [position, value] of ledger.transaction_hashes.entries()) {
        const hash = value.toLowerCase();
        if (!map || !Object.hasOwn(map,hash)) {
          missingTransactionMetadata++;
          continue;
        }
        if (map[hash].includes(account)) observations.push({
          reset, sequence:ledger.sequence, position, hash,
          source:index.source_uri, digest:index.artifact_sha256,
          verification:"Not checked — index only"
        });
      }
    }
  }
  observations.sort((a,b) => b.sequence - a.sequence || a.position - b.position);
  return {observations,missingTransactionMetadata};
}
