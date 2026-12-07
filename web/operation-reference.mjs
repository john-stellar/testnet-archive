import {transactionDetailHref, parseTransactionDetail} from "./transaction-reference.mjs";

function validPosition(value, max) {
  return Number.isInteger(value) && value >= 0 && value <= max;
}

// A hash is a consistency check, not a transaction occurrence identifier.
export function operationDetailHref(reset, sequence, hash, position, operation) {
  if (!validPosition(position, 4294967295) || !validPosition(operation, 99)) {
    throw new Error("Invalid transaction or operation position.");
  }
  return transactionDetailHref(reset, sequence, hash).replace("transaction.html", "operation.html")
    + "&position=" + position + "&operation=" + operation;
}

export function parseOperationDetail(fragment) {
  const match = /^(#reset=[^&]+&ledger=[^&]+&hash=[^&]+)&position=(0|[1-9][0-9]{0,9})&operation=(0|[1-9][0-9]?)$/.exec(fragment);
  if (!match || match[0] !== fragment) throw new Error("Invalid operation detail reference. Open an operation from the explorer.");
  const reference = parseTransactionDetail(match[1]);
  const position = Number(match[2]), operation = Number(match[3]);
  operationDetailHref(reference.reset, reference.sequence, reference.hash, position, operation);
  return {...reference, position, operation};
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
