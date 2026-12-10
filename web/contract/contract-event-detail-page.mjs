import {parseContractEvent, contractEventObservations} from "./contract-event-reference.mjs";
import {transactionDetailHref} from "../transaction/transaction-reference.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {contractDetailHref} from "./contract-reference.mjs";
import {contractEventSummary} from "./contract-events.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {restoreFormFocus} from "../accessibility.mjs";

const el = id => document.getElementById(id);
const title = el("event-title"), form = el("event-detail-form"), input = el("event-indexes");
const status = el("event-status"), detail = el("event-detail");
const actions = el("event-actions"), observations = el("event-observations");
let indexes = null, loading = false;

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = String(value);
  return node;
}

function render() {
  detail.hidden = true;
  actions.replaceChildren();
  observations.replaceChildren();
  title.textContent = "Contract event details";
  let reference;
  try { reference = parseContractEvent(location.hash); }
  catch (error) { status.textContent = error.message; return; }
  const {reset, sequence, hash, position, event} = reference;
  title.textContent = "Contract event " + event + " · Reset " + reset;
  const transaction = element("a", "Containing transaction " + hash);
  transaction.href = transactionDetailHref(reset, sequence, hash);
  const ledger = element("a", "Containing ledger " + sequence);
  ledger.href = ledgerDetailHref(reset, sequence);
  actions.append(transaction, ledger);
  if (loading) { status.textContent = "Reading local indexes…"; return; }
  if (!indexes) { status.textContent = "Select local search indexes to load this event."; return; }
  const records = contractEventObservations(indexes, reference);
  if (!records.length) {
    status.textContent = "No selected index covers this reset and ledger. Other archived batches may contain the event.";
    return;
  }
  for (const [ordinal, observation] of records.entries()) {
    const section = element("section", "");
    section.className = "result";
    section.append(element("h2", "Index observation " + (ordinal + 1)));
    const metadata = element("dl", "");
    const recorded = observation.recorded;
    const details = [
      ["Reset date", reset], ["Ledger sequence", sequence], ["Transaction hash", hash],
      ["Transaction position (zero-based)", position], ["Original event index (zero-based)", event],
      ["Observation", observation.state], ["Event kind", recorded ? (recorded.type === 0 ? "System" : "Contract") : "Unavailable"],
      ["Source", observation.source], ["Recorded artifact SHA-256", observation.digest],
      ["Cryptographic verification", "Not checked — index only"]
    ];
    if (recorded) {
      details.splice(7, 0,
        ["Emitting contract", recorded.address],
        ["Event origin", recorded.source],
        ["Original source index", recorded.source_index],
        ["Operation position", recorded.operation_index ?? "Not applicable"],
        ["Transaction stage", recorded.stage ?? "Not applicable"],
        ["Topics and data", contractEventSummary({hash, events:[recorded], diagnostics:[],
          diagnosticAvailability:{state:"unavailable"}}).split(" | ")[0]]);
    }
    for (const [label, value] of details) {
      metadata.append(element("dt", label), element("dd", value));
    }
    section.append(metadata);
    if (recorded) {
      const link = element("a", "Emitting contract history");
      link.href = contractDetailHref(reset, recorded.address);
      section.append(link);
    }
    observations.append(section);
  }
  detail.hidden = false;
  status.textContent = records.length + " covering index observation(s); " +
    records.filter(record => record.recorded).length + " with this committed event.";
}

input.addEventListener("change", () => { indexes = null; render(); });
document.querySelector('.skip-link[href="#main-content"]').addEventListener("click", event => {
  event.preventDefault();
  el("main-content").focus();
  el("main-content").scrollIntoView();
});
window.addEventListener("hashchange", () => {
  render();
  title.tabIndex = -1;
  title.focus();
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (loading) return;
  const previousFocus = document.activeElement, fieldset = form.querySelector("fieldset");
  indexes = null;
  loading = true;
  fieldset.disabled = true;
  render();
  try {
    parseContractEvent(location.hash);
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
    status.textContent = error.message || "Unable to load contract event details.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
});
render();
