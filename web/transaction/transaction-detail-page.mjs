import {showCoverage} from "../hosted-coverage.mjs";
import {lookupAvailability, lookupAvailabilityMessage, indexedLedgerPresent} from "../record/record-availability.mjs";
import {createCitationView, appendObservationCitation} from "../research-citation.mjs";
import {redirectCanonicalArchiveUrl} from "../canonical-redirects.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {transactionDetails} from "./transaction-details.mjs";
import {appendIndependentArtifactCheck} from "../independent-artifact.mjs";
import {appendCompressedArtifactCheck} from "../compressed-artifact-integrity.mjs";
import {parseTransactionDetail, transactionDetailHref} from "./transaction-reference.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {relatedRecord, sourceObjectDetails, archiveDigestDetails, transactionSourceDetails, appendOriginalArtifact, appendArtifactReference} from "../record/record-navigation.mjs";
import {restoreFormFocus} from "../accessibility.mjs";

redirectCanonicalArchiveUrl();

const title = document.getElementById("transaction-title");
const form = document.getElementById("transaction-detail-form");
const input = document.getElementById("transaction-indexes");
const status = document.getElementById("transaction-status");
const detail = document.getElementById("transaction-detail");
const actions = document.getElementById("transaction-actions");
const observations = document.getElementById("transaction-observations");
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

function render() {
  citation.clear();
  detail.hidden = true;
  permanent.replaceChildren();
  actions.replaceChildren();
  observations.replaceChildren();
  title.textContent = "Transaction details";
  let reference;
  try {
    reference = parseTransactionDetail(location.hash);
    citation.show("transaction", reference);
  } catch (error) {
    status.textContent = error.message;
    return;
  }
  const {reset, sequence, hash} = reference;
  appendPermanentRecordLink(permanent, transactionDetailHref(reset, sequence, hash));
  title.textContent = "Transaction " + hash + " · Reset " + reset;
  if (loading) {
    status.textContent = "Reading local indexes…";
    return;
  }
  if (!indexes) {
    status.textContent = "Select local search indexes to load this transaction.";
    return;
  }
  const record = relatedRecord(indexes, reset, sequence, hash);
  if (!record.observations.length) {
    const state = lookupAvailability(importedCoverage, reset, sequence, {
      assessed: indexedLedgerPresent(indexes, reset, sequence)
    });
    status.textContent = lookupAvailabilityMessage(state, "Transaction");
    return;
  }
  const ledger = element("a", "Containing ledger " + sequence);
  ledger.href = ledgerDetailHref(reset, sequence);
  actions.append(ledger);
  for (const [index, observation] of record.observations.entries()) {
    const section = document.createElement("section");
    section.className = "result";
    section.append(element("h2", "Index observation " + (index + 1)));
    const metadata = document.createElement("dl");
    for (const [label, value] of [
      ["Transaction hash", hash], ["Reset date", reset], ["Ledger sequence", sequence],
      ...transactionDetails(observation, hash),
      ...transactionSourceDetails(observation),
      ...sourceObjectDetails(observation), ...archiveDigestDetails(observation),
      ["Cryptographic verification", "Not checked — index only"]
    ]) metadata.append(element("dt", label), element("dd", value));
    appendOriginalArtifact(document, metadata, observation);
    appendArtifactReference(document, metadata, reset, observation.digest);
    section.append(metadata);
    appendCompressedArtifactCheck(section, observation.digest);
    appendIndependentArtifactCheck(section, observation, reset);
    appendObservationCitation(section, "transaction", reference, observation);
    observations.append(section);
  }
  detail.hidden = false;
  status.textContent = record.observations.length + " index observation(s) for this transaction.";
}

input.addEventListener("change", () => {
  indexes = null;
  render();
});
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
    parseTransactionDetail(location.hash);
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
    status.textContent = error.message || "Unable to load transaction details.";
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
