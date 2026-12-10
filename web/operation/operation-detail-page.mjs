import {createCitationView, appendObservationCitation} from "../research-citation.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {parseOperationDetail, operationDetailHref, operationObservations} from "./operation-reference.mjs";
import {transactionDetailHref} from "../transaction/transaction-reference.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {restoreFormFocus} from "../accessibility.mjs";

const title = document.getElementById("operation-title");
const form = document.getElementById("operation-detail-form");
const input = document.getElementById("operation-indexes");
const status = document.getElementById("operation-status");
const detail = document.getElementById("operation-detail");
const actions = document.getElementById("operation-actions");
const observations = document.getElementById("operation-observations");
const permanent = document.getElementById("permanent-record-link");
const citation = createCitationView(title.parentElement);
let indexes = null;
let loading = false;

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
  title.textContent = "Operation details";
  let reference;
  try {
    reference = parseOperationDetail(location.hash);
    citation.show("operation", reference);
  } catch (error) {
    status.textContent = error.message;
    return;
  }
  const {reset, sequence, hash, position, operation} = reference;
  appendPermanentRecordLink(permanent, operationDetailHref(reset, sequence, hash, position, operation));
  title.textContent = "Operation " + operation + " · Reset " + reset;
  const transaction = element("a", "Containing transaction " + hash);
  transaction.href = transactionDetailHref(reset, sequence, hash);
  const ledger = element("a", "Containing ledger " + sequence);
  ledger.href = ledgerDetailHref(reset, sequence);
  actions.append(transaction, ledger);
  if (loading) {
    status.textContent = "Reading local indexes…";
    return;
  }
  if (!indexes) {
    status.textContent = "Select local search indexes to load this operation.";
    return;
  }
  const records = operationObservations(indexes, reference);
  if (!records.length) {
    status.textContent = "No selected index covers this reset and ledger. Other archived batches may contain the operation.";
    return;
  }
  for (const [index, observation] of records.entries()) {
    const section = document.createElement("section");
    section.className = "result";
    section.append(element("h2", "Index observation " + (index + 1)));
    const metadata = document.createElement("dl");
    for (const [label, value] of [
      ["Reset date", reset], ["Ledger sequence", sequence], ["Transaction hash", hash],
      ["Transaction position (zero-based)", position], ["Operation position (zero-based)", operation],
      ["Observation", observation.state], ["Submitted operation type", observation.type ?? "Unavailable"],
      ["Source", observation.source], ["Recorded artifact SHA-256", observation.digest],
      ["Cryptographic verification", "Not checked — index only"]
    ]) metadata.append(element("dt", label), element("dd", value));
    section.append(metadata);
    appendObservationCitation(section, "operation", reference, observation);
    observations.append(section);
  }
  detail.hidden = false;
  status.textContent = records.length + " covering index observation(s); " +
    records.filter(record => record.type !== null).length + " with this submitted operation.";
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
    parseOperationDetail(location.hash);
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
    status.textContent = error.message || "Unable to load operation details.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
});
render();
