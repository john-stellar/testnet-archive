import {transactionDetailHref, parseTransactionDetail} from "../transaction/transaction-reference.mjs";
import {routeInteger, routeFragment} from "../route-parameters.mjs";

// A hash is a consistency check, not a transaction occurrence identifier.
export function operationDetailHref(reset, sequence, hash, position, operation) {
  try {
    if (typeof position !== "number" || typeof operation !== "number") throw new Error("Invalid route integer.");
    routeInteger(position);
    routeInteger(operation, 0, 99);
  } catch {
    throw new Error("Invalid transaction or operation position.");
  }
  return transactionDetailHref(reset, sequence, hash).replace("transaction.html", "operation.html")
    + "&position=" + position + "&operation=" + operation;
}

export function parseOperationDetail(fragment) {
  try {
    const values = routeFragment(fragment, ["reset", "ledger", "hash", "position", "operation"]);
    const reference = parseTransactionDetail("#reset=" + values.reset +
      "&ledger=" + values.ledger + "&hash=" + values.hash);
    const position = routeInteger(values.position), operation = routeInteger(values.operation, 0, 99);
    return {...reference, position, operation};
  } catch {
    throw new Error("Invalid operation detail reference. Open an operation from the explorer.");
  }
}

// Retain each covering observation, including disagreement and missing metadata.
export function operationObservations(indexes, reference) {
  const {reset, sequence, hash, position, operation} = reference;
  operationDetailHref(reset, sequence, hash, position, operation);
  const normalizedHash = hash.toLowerCase();
  const observations = [];
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    const ledger = index.ledgers[sequence - index.ledgers[0]?.sequence];
    if (!ledger || ledger.sequence !== sequence) continue;
    const hashes = ledger.transaction_hashes.map(value => value.toLowerCase());
    const vector = ledger.transaction_operations?.[normalizedHash];
    let state, type = null;
    if (hashes[position] !== normalizedHash) state = "Transaction position or hash does not match this index";
    else if (hashes.indexOf(normalizedHash) !== hashes.lastIndexOf(normalizedHash)) state = "Ambiguous transaction hash in this index";
    else if (!Array.isArray(vector)) state = "Operation metadata unavailable in this index";
    else if (operation >= vector.length) state = "Operation position not present in this index";
    else { state = "Submitted operation observed"; type = vector[operation]; }
    observations.push({source:index.source_uri, digest:index.artifact_sha256, state, type});
  }
  return observations;
}
