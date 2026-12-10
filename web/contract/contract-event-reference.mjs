import {transactionDetailHref, parseTransactionDetail} from "../transaction/transaction-reference.mjs";

const MAX_POSITION = 4294967295;

function validPosition(value) {
  return Number.isInteger(value) && value >= 0 && value <= MAX_POSITION;
}

// The original transaction-local event index is stable across emitter filters.
export function contractEventHref(reset, sequence, hash, position, event) {
  if (!validPosition(position) || !validPosition(event)) {
    throw new Error("Invalid transaction or contract event position.");
  }
  return transactionDetailHref(reset, sequence, hash).replace("transaction.html", "contract-event.html")
    + "&position=" + position + "&event=" + event;
}

export function parseContractEvent(fragment) {
  const match = /^(#reset=[^&]+&ledger=[^&]+&hash=[^&]+)&position=(0|[1-9][0-9]{0,9})&event=(0|[1-9][0-9]{0,9})$/.exec(fragment);
  if (!match || match[0] !== fragment) {
    throw new Error("Invalid contract event reference. Open an event from the explorer.");
  }
  const reference = parseTransactionDetail(match[1]);
  const position = Number(match[2]), event = Number(match[3]);
  contractEventHref(reference.reset, reference.sequence, reference.hash, position, event);
  return {...reference, position, event};
}

// No source is preferred over another: keep missing, conflicting, and legacy
// index observations separate, and never substitute diagnostics for events.
export function contractEventObservations(indexes, reference) {
  const {reset, sequence, hash, position, event} = reference;
  contractEventHref(reset, sequence, hash, position, event);
  const observations = [];
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    const ledger = index.ledgers[sequence - index.ledgers[0]?.sequence];
    if (!ledger || ledger.sequence !== sequence) continue;
    const hashes = ledger.transaction_hashes.map(value => value.toLowerCase());
    const events = ledger.transaction_contract_events?.[hash];
    let state, recorded = null;
    if (hashes[position] !== hash) state = "Transaction position or hash does not match this index";
    else if (hashes.indexOf(hash) !== hashes.lastIndexOf(hash)) state = "Ambiguous transaction hash in this index";
    else if (!Array.isArray(events)) state = "Contract event metadata unavailable in this index";
    else {
      recorded = events.find(row => row.event_index === event) ?? null;
      state = recorded ? "Committed event observed" : "Original event index not present in this index";
    }
    observations.push({source:index.source_uri, digest:index.artifact_sha256, state, recorded});
  }
  return observations;
}
