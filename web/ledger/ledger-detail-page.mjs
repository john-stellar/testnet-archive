import {showCoverage} from "../hosted-coverage.mjs";
import {lookupAvailability, lookupAvailabilityMessage} from "../record/record-availability.mjs";
import {createCitationView, appendObservationCitation} from "../research-citation.mjs";
import {redirectCanonicalArchiveUrl} from "../canonical-redirects.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {appendCompressedArtifactCheck} from "../compressed-artifact-integrity.mjs";
import {appendIndependentArtifactCheck} from "../independent-artifact.mjs";
import {parseLedgerDetail, ledgerDetailHref} from "./ledger-reference.mjs";
import {transactionDetailHref} from "../transaction/transaction-reference.mjs";
import {formatCloseTime, readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {relatedRecord, ledgerActivityDetails, ledgerCommitmentDetails, ledgerTransactionOutcomeDetails, missingAdjacentLedgerMessage, sourceObjectDetails, archiveDigestDetails, recordVerificationDetails, appendOriginalArtifact, appendArtifactReference} from "../record/record-navigation.mjs";
import {restoreFormFocus} from "../accessibility.mjs";
import {appendLedgerHeader} from "./ledger-header-display.mjs";
import {ledgerSorobanDetails} from "./ledger-soroban.mjs";
import {ledgerChainDetails} from "./ledger-chain-display.mjs";

redirectCanonicalArchiveUrl();

const title = document.getElementById("ledger-title");
const form = document.getElementById("ledger-detail-form");
const input = document.getElementById("ledger-indexes");
const status = document.getElementById("ledger-status");
const detail = document.getElementById("ledger-detail");
const adjacent = document.getElementById("ledger-adjacent");
const observations = document.getElementById("ledger-observations");
const permanent = document.getElementById("permanent-record-link");
const citation = createCitationView(title.parentElement);
let indexes = null;
let loading = false;
let importedCoverage = {state: "loading"};

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function link(reset, sequence, label) {
  const node = element("a", label + " " + sequence);
  node.href = ledgerDetailHref(reset, sequence);
  return node;
}

function render() {
  citation.clear();
  detail.hidden = true;
  permanent.replaceChildren();
  adjacent.replaceChildren();
  observations.replaceChildren();
  title.textContent = "Ledger details";
  let reference;
  try {
    reference = parseLedgerDetail(location.hash);
    citation.show("ledger", reference);
  } catch (error) {
    status.textContent = error.message;
    return;
  }
  const {reset, sequence} = reference;
  appendPermanentRecordLink(permanent, ledgerDetailHref(reset, sequence));
  title.textContent = "Ledger " + sequence + " · Reset " + reset;
  if (loading) {
    status.textContent = "Reading local indexes…";
    return;
  }
  if (!indexes) {
    status.textContent = "Select local search indexes to load this ledger.";
    return;
  }
  const record = relatedRecord(indexes, reset, sequence);
  if (!record.observations.length) {
    const state = lookupAvailability(importedCoverage, reset, sequence);
    status.textContent = lookupAvailabilityMessage(state, "Ledger") +
      " No ledger evidence was found in the selected indexes.";
    return;
  }
  if (record.previous !== null) adjacent.append(link(reset, record.previous, "Previous ledger"));
  else adjacent.append(element("span", missingAdjacentLedgerMessage(sequence, "previous")));
  if (record.next !== null) adjacent.append(link(reset, record.next, "Next ledger"));
  else adjacent.append(element("span", missingAdjacentLedgerMessage(sequence, "next")));
  for (const [index, observation] of record.observations.entries()) {
    const section = document.createElement("section");
    section.className = "result";
    section.append(element("h2", "Index observation " + (index + 1)));
    const metadata = document.createElement("dl");
    for (const [label, value] of [
      ["Reset date", reset], ["Ledger sequence", sequence],
      ["Ledger close time (UTC)", observation.closeTime === undefined ? "Unavailable — regenerate index" : formatCloseTime(observation.closeTime)],
      ["Ledger hash", observation.ledgerHash ?? "Unavailable — regenerate this index"],
      ["Previous ledger hash", observation.previousLedgerHash ?? "Unavailable — regenerate this index"],
      ...ledgerChainDetails(indexes, reset, sequence, observation),
      ...ledgerSorobanDetails(observation),
      ...sourceObjectDetails(observation), ...archiveDigestDetails(observation),
      ...recordVerificationDetails(observation),
      ["Transaction count", observation.hashes.length],
      ...ledgerActivityDetails(observation),
      ...ledgerTransactionOutcomeDetails(observation),
      ...ledgerCommitmentDetails(observation),
      ["Other cryptographic verification", "Not checked — index only"]
    ]) metadata.append(element("dt", label), element("dd", value));
    metadata.append(element("dt", "Protocol version"),
      element("dd", observation.protocolVersion ?? "Unavailable — regenerate this index"));
    appendOriginalArtifact(document, metadata, observation);
    appendArtifactReference(document, metadata, reset, observation.digest);
    section.append(metadata);
    appendCompressedArtifactCheck(section, observation.digest);
    appendIndependentArtifactCheck(section, observation, reset);
    appendLedgerHeader(section, observation.ledgerHeader, observation.ledgerHash);
    section.append(element("h3", "Transaction hashes"));
    if (!observation.hashes.length) {
      section.append(element("p", "No transactions in this indexed ledger."));
    } else {
      const list = document.createElement("ol");
      for (const hash of observation.hashes) {
        const item = document.createElement("li");
        const transaction = element("a", hash);
        transaction.href = transactionDetailHref(reset, sequence, hash);
        item.append(transaction);
        list.append(item);
      }
      section.append(list);
    }
    appendObservationCitation(section, "ledger", reference, observation);
    observations.append(section);
  }
  detail.hidden = false;
  status.textContent = record.observations.length + " index observation(s) for this ledger.";
}

input.addEventListener("change", () => {
  indexes = null;
  render();
});
// The fragment identifies a ledger, not a scroll target. Keep that identity
// when the keyboard-accessible skip link moves focus to the main content.
document.querySelector('.skip-link[href="#main-content"]').addEventListener("click", event => {
  event.preventDefault();
  const main = document.getElementById("main-content");
  main.focus();
  main.scrollIntoView();
});
window.addEventListener("hashchange", () => {
  redirectCanonicalArchiveUrl();
  render();
  title.tabIndex = -1;
  title.focus();
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (loading) return;
  const previousFocus = document.activeElement;
  const fieldset = form.querySelector("fieldset");
  indexes = null;
  loading = true;
  fieldset.disabled = true;
  render();
  try {
    parseLedgerDetail(location.hash);
    const files = Array.from(input.files);
    if (!files.length || files.length > 100 ||
        files.reduce((total, file) => total + file.size, 0) > MAX_TOTAL_BYTES) {
      throw new Error("Select 1–100 search indexes totaling at most 128 MiB.");
    }
    const loaded = [];
    for (const file of files) {
      try { loaded.push(await readIndex(file)); }
      catch (error) { throw new Error(file.name + ": " + error.message); }
    }
    indexes = loaded;
    loading = false;
    render();
  } catch (error) {
    status.textContent = error.message || "Unable to load ledger details.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
});
render();
void showCoverage(result => {
  importedCoverage = result;
  if (!loading) render();
});
