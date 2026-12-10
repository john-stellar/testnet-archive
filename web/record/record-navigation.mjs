import {indexedLedgerPresent} from "./record-availability.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {transactionDetails} from "../transaction/transaction-details.mjs";
import {artifactDetailHref} from "../artifact/artifact-reference.mjs";
import {appendIndependentArtifactCheck} from "../independent-artifact.mjs";
import {appendCompressedArtifactCheck} from "../compressed-artifact-integrity.mjs";
import {validDate} from "../manifest.mjs";
import {ledgerChainDetails} from "../ledger/ledger-chain-display.mjs";
import {appendLedgerHeader} from "../ledger/ledger-header-display.mjs";
import {formatCloseTime} from "../search/search.mjs";
import {historicalDownload, originalSourceObject} from "../downloads.mjs";
import {downloadTransactionRecord} from "../transaction/transaction-download.mjs";
import {transactionXdrDetails} from "../transaction/transaction-xdr.mjs";
import {transactionChangeDetails} from "../transaction/transaction-changes.mjs";
import {transactionEnvelopeDetails, transactionEnvelopeObservation} from "../transaction/transaction-envelopes.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {headerFieldRows} from "../ledger/ledger-header-fields.mjs";
import {transactionDetailHref} from "../transaction/transaction-reference.mjs";
import {ledgerSorobanDetails} from "../ledger/ledger-soroban.mjs";
import {transactionConditionDetails} from "../transaction/transaction-conditions.mjs";
import {transactionSignatureDetails} from "../transaction/transaction-signatures.mjs";
import {transactionResultDetails} from "../transaction/transaction-results.mjs";
import {transactionOperationDetails} from "../transaction/transaction-operations.mjs";

const MAX_LEDGER = 4294967295;
const HASH = /^[0-9a-f]{64}$/i;

// A ledger number alone is not an identity on Testnet. Keep the reset and
// sequence even for transaction lookups, and retain each index observation.
export function relatedRecord(indexes, reset, sequence, hash = null) {
  if (!validDate(reset) || !Number.isInteger(sequence) || sequence < 2 ||
      sequence > MAX_LEDGER || (hash !== null && (typeof hash !== "string" || !HASH.test(hash)))) {
    throw new Error("Invalid reset-qualified record reference.");
  }
  const transaction = hash === null ? null : hash.toLowerCase();
  const observations = [];
  let previous = false, next = false;
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    // Validated indexes contain contiguous ledgers ordered by sequence.
    const first = index.ledgers[0]?.sequence;
    const last = index.ledgers.at(-1)?.sequence;
    if (sequence > 2 && first <= sequence - 1 && last >= sequence - 1) previous = true;
    if (sequence < MAX_LEDGER && first <= sequence + 1 && last >= sequence + 1) next = true;
    const ledger = index.ledgers[sequence - first];
    if (!ledger || ledger.sequence !== sequence) continue;
    const hashes = ledger.transaction_hashes.map(value => value.toLowerCase());
    const position = transaction === null ? -1 : hashes.indexOf(transaction);
    if (transaction !== null && position < 0) continue;
    // A repeated hash cannot identify a unique processing result.
    const fees = position >= 0 && position === hashes.lastIndexOf(transaction)
      ? ledger.transaction_fees?.[position] : null;
    const version = ledger.protocol_version;
    observations.push({
      protocolVersion: Number.isInteger(version) && version >= 0 && version <= MAX_LEDGER
        ? version : null,
      ledgerHash: ledger.ledger_hash?.toLowerCase() ?? null,
      previousLedgerHash: ledger.previous_ledger_hash?.toLowerCase() ?? null,
      transactionCloseTime: ledger.close_time,
      sorobanResources: ledger.soroban_resources ?? null,
      operationCount: ledger.operation_count ?? null,
      eventCount: ledger.event_count ?? null,
      ledgerHeader: ledger.ledger_header ?? null,
      successfulTransactionCount: ledger.successful_transaction_count ?? null,
      failedTransactionCount: ledger.failed_transaction_count ?? null,
      headerFields: ledger.header_fields ?? null,
      source: index.source_uri, digest: index.artifact_sha256, hashes,
      recordVerification: index.record_verification ?? null,
      manifestDigest: index.manifest_sha256 ?? null,
      ...(Object.hasOwn(ledger, "close_time") ? {closeTime: ledger.close_time} : {}),
      capturedAt: index.captured_at_utc ?? null,
      sourceObject: originalSourceObject(index.source_uri,reset,first,last),
      transactionChanges: transaction === null || position !== hashes.lastIndexOf(transaction) ? null :
        ledger.transaction_state_changes?.[transaction] ?? null,
      transactionXdr: position >= 0 && position === hashes.lastIndexOf(transaction)
        ? ledger.transaction_xdr?.[transaction] ?? null : null,
      transactionEnvelope: transactionEnvelopeObservation(ledger, transaction),
      ...(transaction === null ? {} : {transactionSource: position === hashes.lastIndexOf(transaction)
        ? ledger.transaction_sources?.[transaction] ?? null : null}),
      feeBid: fees?.fee_bid_stroops ?? null,
      feeCharged: fees?.fee_charged_stroops ?? null,
      transactionSignatures: position >= 0 && position === hashes.lastIndexOf(transaction)
        ? ledger.transaction_signatures?.[transaction] ?? null : null,
      transactionOperations: position < 0 || position !== hashes.lastIndexOf(transaction) ? null :
        ledger.transaction_operations?.[transaction] ?? null,
      transactionResult: transaction === null || position !== hashes.lastIndexOf(transaction) ? null :
        ledger.transaction_results?.[transaction] ?? null,
      transactionConditions: transaction === null ? null :
        ledger.transaction_memo_preconditions?.[transaction] ?? null,
      txSetHash: ledger.tx_set_hash?.toLowerCase() ?? null,
      txSetResultHash: ledger.tx_set_result_hash?.toLowerCase() ?? null,
      baseFee: ledger.base_fee ?? ledger.header_fields?.base_fee ?? null,
      baseReserve: ledger.base_reserve ?? ledger.header_fields?.base_reserve ?? null,
      maxTxSetSize: ledger.max_tx_set_size ?? ledger.header_fields?.max_tx_set_size ?? null
    });
  }
  return {
    reset, sequence, hash: transaction, observations,
    previous: observations.length && previous ? sequence - 1 : null,
    next: observations.length && next ? sequence + 1 : null
  };
}

// A missing neighbor is a statement about selected indexes, not the archive.
export function missingAdjacentLedgerMessage(sequence, direction) {
  const previous = direction === "previous";
  const label = previous ? "Previous ledger" : "Next ledger";
  if ((previous && sequence === 2) || (!previous && sequence === MAX_LEDGER)) {
    return label + ": outside the supported ledger sequence range.";
  }
  return label + " " + (sequence + (previous ? -1 : 1)) +
    ": missing from the selected indexes for this reset.";
}

export function sourceObjectDetails(observation) {
  return [
    ["Source", observation.source],
    ["Original source object (reset-qualified key)", observation.sourceObject ??
      "Unavailable — source URI does not identify an exact matching Galexie object"],
    ["Original collection timestamp (UTC)", observation.capturedAt ?? "Unavailable in this index"]
  ];
}

// The selected JSON is a claim by the index exporter, not a fresh byte check.
export function recordVerificationDetails(observation) {
  const evidence = observation.recordVerification;
  const unavailable = "Not recorded — regenerate this index from XDR";
  return [
    ["XDR decoding", evidence ? "Passed at index export (recorded only; canonical round-trip)" : unavailable],
    ["Ledger sequence verification", evidence ?
      "Passed at index export (recorded only; exact range " + evidence.first + "–" + evidence.last + ")" : unavailable]
  ];
}

// Only the exact source object validated against the index batch is linkable.
// Reconstruct its URL using the public download validator, not arbitrary URI text.
export function appendOriginalArtifact(doc, metadata, observation) {
  const term = doc.createElement("dt");
  term.textContent = "Original compressed artifact";
  const value = doc.createElement("dd");
  value.textContent = "Unavailable — no exact matching public artifact";
  if (observation.sourceObject) {
    const split = observation.sourceObject.indexOf("/");
    try {
      const object = historicalDownload(observation.sourceObject.slice(0, split),
        observation.sourceObject.slice(split + 1));
      if (object.url === observation.source) {
        const anchor = doc.createElement("a");
        anchor.textContent = "Download original compressed artifact";
        anchor.href = object.url;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        value.textContent = "";
        value.append(anchor);
        const notice = doc.createElement("span");
        notice.textContent = " (opens in a new tab; availability and bytes not checked)";
        value.append(notice);
      }
    } catch {
      // Malformed or legacy provenance remains non-linkable.
    }
  }
  metadata.append(term, value);
}

export function appendArtifactReference(doc, metadata, reset, digest) {
  const term = doc.createElement("dt");
  term.textContent = "Content-addressed artifact";
  const value = doc.createElement("dd");
  const anchor = doc.createElement("a");
  anchor.textContent = "View artifact by SHA-256";
  anchor.href = artifactDetailHref(reset, digest);
  value.append(anchor);
  metadata.append(term, value);
}

export function archiveDigestDetails(observation) {
  return [
    ["Recorded artifact SHA-256", observation.digest],
    ["Recorded manifest SHA-256", observation.manifestDigest ?? "Unavailable — regenerate this index"]
  ];
}

export function ledgerTransactionOutcomeDetails(observation) {
  const unavailable = "Unavailable in this index — regenerate from XDR";
  return [
    ["Successful transaction count", observation.successfulTransactionCount ?? unavailable],
    ["Failed transaction count", observation.failedTransactionCount ?? unavailable]
  ];
}

export function ledgerActivityDetails(observation) {
  const unavailable = "Unavailable in this index — regenerate from XDR if available";
  return [
    ["Operation count", observation.operationCount ?? unavailable],
    ["Recorded event count (excluding diagnostics)", observation.eventCount ?? unavailable]
  ];
}

export function transactionSourceDetails(observation) {
  const unavailable = "Unavailable in this index — regenerate from XDR";
  return [
    ["Source account", observation.transactionSource?.source_account ?? unavailable],
    ["Sequence number", observation.transactionSource?.sequence_number ?? unavailable]
  ];
}

export function ledgerCommitmentDetails(observation) {
  const unavailable = "Unavailable in this index — regenerate from XDR";
  return [
    ["Transaction-set hash", observation.txSetHash ?? unavailable],
    ["Transaction-result set hash", observation.txSetResultHash ?? unavailable],
    ["Base fee (stroops)", observation.baseFee ?? unavailable],
    ["Base reserve (stroops)", observation.baseReserve ?? unavailable],
    ["Maximum transaction-set size (header limit)", observation.maxTxSetSize ?? unavailable],
    ...headerFieldRows(observation.headerFields).filter(([label]) =>
      !["Base fee (stroops)", "Base reserve (stroops)", "Maximum transaction-set size"].includes(label))
  ];
}

// Navigation stays in the current page so selected files do not need to be
// reopened. Index-provided text is never interpreted as markup; only validated
// public artifact URLs become external links.
export function createRecordNavigator(output, getIndexes) {
  const doc = output.ownerDocument;
  const panel = doc.createElement("section");
  panel.className = "result";
  panel.hidden = true;
  const heading = doc.createElement("h3");
  heading.tabIndex = -1;
  heading.id = "related-record-heading";
  panel.setAttribute("aria-labelledby", heading.id);
  output.append(panel);

  function element(tag, value) {
    const node = doc.createElement(tag);
    node.textContent = value;
    return node;
  }

  function button(label, action, description = label) {
    const node = element("button", label);
    node.type = "button";
    node.setAttribute("aria-label", description);
    node.addEventListener("click", action);
    return node;
  }

  function recordButton(reset, sequence, hash = null, label = null) {
    const name = hash === null ? "Ledger " + sequence : "Transaction " + hash;
    return button(label ?? name, () => open(reset, sequence, hash),
      (label ?? name) + " in reset " + reset + (hash === null ? "" : ", ledger " + sequence));
  }

  function open(reset, sequence, hash = null) {
    const record = relatedRecord(getIndexes() ?? [], reset, sequence, hash);
    heading.textContent = (record.hash === null ? "Ledger " + sequence : "Transaction " + record.hash)
      + " · Reset " + reset;
    const notice = element("p", "Related records are from the selected local indexes only. Index observations are not independently verified.");
    notice.className = "hint";
    const actions = doc.createElement("div");
    actions.className = "record-actions";
    actions.append(button("Back to search results", () => {
      clear();
      const resultsHeading = output.querySelector("h2");
      resultsHeading.tabIndex = -1;
      resultsHeading.focus();
    }));
    if (record.observations.length) {
      if (record.hash !== null) {
        actions.append(recordButton(reset, sequence, null, "Containing ledger " + sequence));
        const detail = element("a", "Open transaction detail page");
        detail.href = transactionDetailHref(reset, sequence, record.hash);
        actions.append(detail);
        actions.append(button("Download transaction record (JSON)", () => downloadTransactionRecord(doc, record)));
      } else {
        const detail = element("a", "Open ledger detail page");
        detail.href = ledgerDetailHref(reset, sequence);
        actions.append(detail);
        if (record.previous !== null) actions.append(recordButton(reset, record.previous, null, "Previous ledger " + record.previous));
        else actions.append(element("span", missingAdjacentLedgerMessage(sequence, "previous")));
        if (record.next !== null) actions.append(recordButton(reset, record.next, null, "Next ledger " + record.next));
        else actions.append(element("span", missingAdjacentLedgerMessage(sequence, "next")));
      }
    }
    panel.replaceChildren(heading, notice, actions);
    appendPermanentRecordLink(actions, record.hash === null
      ? ledgerDetailHref(reset, sequence) : transactionDetailHref(reset, sequence, record.hash),
      {doc});
    if (!record.observations.length) {
      const examined = record.hash !== null && indexedLedgerPresent(getIndexes() ?? [], reset, sequence);
      panel.append(element("p", examined
        ? "Transaction is absent from the selected indexed ledger. Other imported observations may differ."
        : "No matching ledger in the selected indexes. Import coverage and archive-wide absence are unknown."));
    }
    for (const observation of record.observations) {
      const group = doc.createElement("section");
      group.className = "result";
      group.append(element("h3", "Index observation"));
      const details = doc.createElement("dl");
      for (const [label, value] of [
        ["Ledger close time (UTC)", observation.closeTime === undefined ? "Unavailable — regenerate index" : formatCloseTime(observation.closeTime)],
        ...(record.hash === null ? [
          ["Ledger hash", observation.ledgerHash ?? "Unavailable — regenerate this index"],
          ["Previous ledger hash", observation.previousLedgerHash ?? "Unavailable — regenerate this index"],
          ...ledgerChainDetails(getIndexes() ?? [], reset, sequence, observation)
        ] : []),
        ...sourceObjectDetails(observation),
        ...archiveDigestDetails(observation),
        ...recordVerificationDetails(observation),
        ["Transaction count", observation.hashes.length],
        ...(record.hash === null ? ledgerSorobanDetails(observation) : []),
        ...(record.hash === null ? [...ledgerTransactionOutcomeDetails(observation), ...ledgerActivityDetails(observation), ...ledgerCommitmentDetails(observation)] : [
          ...transactionDetails(observation, record.hash),
          ...transactionSourceDetails(observation),
          ...transactionEnvelopeDetails(observation.transactionEnvelope),
          ...transactionXdrDetails(observation.transactionXdr),
          ["Fee bid (stroops)", observation.feeBid ?? "Unavailable in this index"],
          ["Actual fee charged (stroops)", observation.feeCharged ?? "Unavailable in this index"],
          ...transactionResultDetails(observation.transactionResult),
          ...transactionConditionDetails(observation.transactionConditions),
          ...transactionOperationDetails(observation.transactionOperations),
          ...transactionChangeDetails(observation.transactionChanges),
          ...transactionSignatureDetails(observation.transactionSignatures)
        ])
      ]) details.append(element("dt", label), element("dd", value));
      appendOriginalArtifact(doc, details, observation);
      appendArtifactReference(doc, details, reset, observation.digest);
      if (record.hash === null) {
        details.append(element("dt", "Protocol version"),
          element("dd", observation.protocolVersion ?? "Unavailable — regenerate this index"));
      }
      group.append(details);
      appendCompressedArtifactCheck(group, observation.digest);
      appendIndependentArtifactCheck(group, observation, reset);
      if (record.hash !== null) group.append(element("p", "Submitted operations describe the envelope, not applied effects. Operation positions are zero-based."));
      if (record.hash === null) {
        appendLedgerHeader(group, observation.ledgerHeader, observation.ledgerHash);
        if (!observation.hashes.length) group.append(element("p", "No transactions in this indexed ledger."));
        else {
          group.append(element("h3", "Transactions in this ledger"));
          const list = doc.createElement("ul");
          for (const transaction of new Set(observation.hashes)) {
            const item = doc.createElement("li");
            item.append(recordButton(reset, sequence, transaction, transaction));
            list.append(item);
          }
          group.append(list);
        }
      }
      panel.append(group);
    }
    panel.hidden = false;
    heading.focus();
  }

  function clear() {
    panel.hidden = true;
    panel.replaceChildren();
  }

  return {recordButton, clear};
}
