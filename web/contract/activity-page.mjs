import {prepareResultTables, restoreFormFocus} from "../accessibility.mjs";
import {formatCloseTime, readIndex, indexesForReset, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {contractAddress, contractActivityPage, contractReferenceStatus, contractInvocationSummary, contractArgumentSummary} from "./activity.mjs";
import {contractEventSummary} from "./events.mjs";
import {contractEventHref} from "./event-reference.mjs";
import {contractStorageSummary} from "./storage.mjs";
import {contractLifecycleSummary} from "./lifecycle.mjs";
import {createRecordNavigator} from "../record/navigation.mjs";
import {contractDetailHref} from "./reference.mjs";
import {downloadContractRecord} from "./download.mjs";
import {readContractArchive} from "./archive.mjs";
import {findPublishedContracts, loadPublishedContract} from "./published.mjs";
import {archiveArguments, renderArchiveSnapshot} from "./archive-view.mjs";

const el = id => document.getElementById(id);
const form = el("contract-search"), input = el("contract-indexes"), address = el("contract-address");
const reset = el("contract-reset"), status = el("contract-status"), output = el("contract-output");
const rows = el("contract-rows"), previous = el("previous-contracts"), next = el("next-contracts");
const heading = output.querySelector("h2");
const snapshot = el("contract-archive-snapshot");
const filters = el("contract-filter-options"), evidenceToggle = el("contract-evidence-toggle");
const activityTable = el("contract-activity-table"), evidenceHint = el("contract-evidence-hint");
const evidenceColumns = new Set([4,7,8,9,10,11,12,13,14]);
let evidenceVisible = false;
let indexes = null, bundle = null, selected = [], cursors = [], continuation = null, pageNumber = 0, query = "";
prepareResultTables();
const navigator = createRecordNavigator(output, () => selected);

function clear() {
  navigator.clear();
  renderArchiveSnapshot(snapshot,null);
  selected = [];
  cursors = [];
  continuation = null;
  pageNumber = 0;
  output.hidden = true;
  rows.replaceChildren();
  previous.disabled = next.disabled = true;
  status.textContent = "";
}
input.addEventListener("change", () => {
  indexes = bundle = null;
  clear();
  const files = Array.from(input.files);
  filters.open = !files.some(file => /\.zip$/i.test(file.name));
});
evidenceToggle.addEventListener("click", () => {
  evidenceVisible = !evidenceVisible;
  evidenceToggle.setAttribute("aria-expanded", String(evidenceVisible));
  evidenceToggle.textContent = evidenceVisible ? "Hide technical evidence" : "Show technical evidence";
  evidenceHint.hidden = !evidenceVisible;
  activityTable.classList.toggle("show-evidence", evidenceVisible);
  for (const cell of activityTable.querySelectorAll("[data-contract-evidence]")) cell.hidden = !evidenceVisible;
});
for (const field of [address, reset]) field.addEventListener("input", clear);

function renderPage() {
  navigator.clear();
  const page = contractActivityPage(selected, query, cursors[pageNumber]);
  continuation = page.nextCursor;
  const fragment = document.createDocumentFragment();
  for (const row of page.rows) {
    const tr = document.createElement("tr");
    const detail = document.createElement("a");
    detail.href = contractDetailHref(row.reset,query);
    detail.textContent = row.reset;
    detail.setAttribute("aria-label","Contract details in reset " + row.reset);
    let download = "—";
    if (row.hash) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Download JSON";
      button.setAttribute("aria-label","Download event and invocation record for transaction " +
        row.hash + ", ledger " + row.sequence + ", reset " + row.reset + ", source " + row.source);
      button.addEventListener("click", () => {
        try { downloadContractRecord(document, selected[row.ordinal], row.sequence, row.position, query); }
        catch (error) { status.textContent = error.message || "Unable to download contract record."; }
      });
      download = button;
    }
    let events = "—";
    if (row.hash && row.events?.length) {
      const list = document.createElement("span");
      for (const event of row.events) {
        const link = document.createElement("a");
        link.href = contractEventHref(row.reset,row.sequence,row.hash,row.position,event.event_index);
        link.textContent = "Event " + event.event_index;
        link.setAttribute("aria-label","Original contract event " + event.event_index +
          " in transaction " + row.hash + ", ledger " + row.sequence + ", reset " + row.reset);
        if (list.childNodes.length) list.append(document.createTextNode(", "));
        list.append(link);
      }
      events = list;
    }
    const ledger = document.createElement("div");
    ledger.append(navigator.recordButton(row.reset, row.sequence, null, String(row.sequence)));
    if (row.closeTime !== undefined) {
      const time = document.createElement("div");
      time.className = "hint";
      time.textContent = formatCloseTime(row.closeTime);
      ledger.append(time);
    }
    const values = [detail, ledger,
      row.kind, row.hash ? navigator.recordButton(row.reset, row.sequence, row.hash, row.hash) : "—",
      row.hash ? row.position : "—", contractReferenceStatus(row), contractInvocationSummary(row),
      archiveArguments(row,bundle,query) ?? contractArgumentSummary(row), row.source, row.digest,
      contractStorageSummary(row), contractEventSummary(row), events, contractLifecycleSummary(row), download];
    for (const [column, value] of values.entries()) {
      const td = document.createElement("td");
      if (evidenceColumns.has(column)) {
        td.dataset.contractEvidence = "";
        td.hidden = !evidenceVisible;
      }
      if (typeof value === "object") td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  rows.replaceChildren(fragment);
  output.hidden = !page.rows.length;
  previous.disabled = pageNumber === 0;
  next.disabled = continuation === null;
  status.textContent = page.rows.length
    ? "Page " + (pageNumber + 1) + " · " + page.rows.length + " reference observation(s)." +
      (next.disabled ? " End of selected history." : "")
    : "No matching contract references in the selected indexes. Other archived batches may contain this address.";
  if (selected.some(index => index.ledgers.some(ledger => !Object.hasOwn(ledger, "contract_addresses")))) {
    status.textContent += " Some ledgers lack contract metadata; regenerate their indexes.";
  }
}

function move(direction) {
  if (output.hidden || (direction > 0 ? continuation === null : pageNumber === 0)) return;
  if (direction > 0) cursors[++pageNumber] = continuation;
  else pageNumber--;
  renderPage();
  heading.focus();
}
previous.addEventListener("click", () => move(-1));
next.addEventListener("click", () => move(1));

form.addEventListener("submit", async event => {
  event.preventDefault();
  const focus = document.activeElement, fieldset = form.querySelector("fieldset");
  clear();
  fieldset.disabled = true;
  try {
    const files = Array.from(input.files);
    if (!files.length) {
      indexes = bundle = null;
      const contract = contractAddress(address.value);
      status.textContent = "Finding published contract archives…";
      const matches = await findPublishedContracts(contract, reset.value);
      if (!matches.length) throw new Error("No published contract archive matches this scope. Other retained batches may contain this contract; optionally select local indexes.");
      if (matches.length > 1) {
        status.textContent = "Select a published Testnet reset: ";
        for (const entry of matches) {
          const link = document.createElement("a");
          link.href = contractDetailHref(entry.reset,entry.contract);
          link.textContent = entry.reset;
          status.append(link, document.createTextNode(" "));
        }
        return;
      }
      status.textContent = "Loading published contract archive…";
      bundle = await loadPublishedContract(matches[0]);
      indexes = bundle.indexes;
      reset.value = bundle.coverage.reset_date;
    }
    if (!indexes) {
      if (!files.length || files.length > 100 ||
          files.reduce((total, file) => total + file.size, 0) > MAX_TOTAL_BYTES) {
        throw new Error("Select 1–100 search indexes totaling at most 128 MiB.");
      }
      if (files.some(file => /\.zip$/i.test(file.name))) {
        if (files.length !== 1) throw new Error("Select one contract archive ZIP by itself.");
        status.textContent = "Reading the contract archive…";
        bundle = await readContractArchive(files[0]);
        indexes = bundle.indexes;
        address.value = bundle.coverage.contract;
        reset.value = bundle.coverage.reset_date;
      } else {
        filters.open = true;
        contractAddress(address.value);
        status.textContent = "Reading local indexes…";
        const loaded = [];
        for (const file of files) {
          try { loaded.push(await readIndex(file)); }
          catch (error) { throw new Error(file.name + ": " + error.message); }
        }
        indexes = loaded;
      }
    }
    query = contractAddress(address.value);
    selected = indexesForReset(indexes, reset.value);
    if (bundle?.coverage.contract === query && (!reset.value || bundle.coverage.reset_date === reset.value)) {
      renderArchiveSnapshot(snapshot,bundle);
    }
    cursors = [null];
    renderPage();
  } catch (error) {
    status.textContent = error.message || "Unable to search contract activity.";
  } finally {
    fieldset.disabled = false;
    restoreFormFocus(focus, form);
  }
});
