import {operationDetailHref} from "./operation-reference.mjs";
import {prepareResultTables, restoreFormFocus} from "../accessibility.mjs";
import {operationTypeContext} from "../classic-operation-types.mjs";
import {operationResultSummary} from "./operation-results.mjs";
import {offerSummary} from "./operation-offers.mjs";
import {trustlineSummary} from "./operation-trustlines.mjs";
import {readIndex, indexesForReset, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {operationPage, operationFilters} from "./operation-listing.mjs";
import {assetActivityFilter} from "../asset/asset-activity.mjs";
import {transferSummary} from "./operation-transfers.mjs";
import {configurationSummary} from "./operation-configuration.mjs";
import {hostFunctionSummary} from "./operation-host-functions.mjs";
import {claimableBalanceSummary} from "./operation-claimable-balances.mjs";
import {rawOperationDetails} from "./operation-raw.mjs";

const el = id => document.getElementById(id);
const form = el("operation-listing"), input = el("indexes"), reset = el("operation-reset");
const type = el("operation-type"), account = el("operation-account"), asset = el("operation-asset");
const status = el("operation-status"), output = el("operation-output"), rows = el("operation-rows");
const previous = el("previous-operations"), next = el("next-operations");
const heading = output.querySelector("h2");
let indexes = null, selected = [], cursors = [], continuation = null, pageNumber = 0, filters = {};
prepareResultTables();

function clear() {
  selected = [];
  cursors = [];
  continuation = null;
  pageNumber = 0;
  output.hidden = true;
  rows.replaceChildren();
  previous.disabled = next.disabled = true;
  status.textContent = "";
}
input.addEventListener("change", () => { indexes = null; clear(); });
for (const field of [reset, type, account, asset]) field.addEventListener("input", clear);

function renderPage() {
  const page = operationPage(selected, cursors[pageNumber], 50, filters);
  continuation = page.nextCursor;
  const fragment = document.createDocumentFragment();
  for (const row of page.rows) {
    const tr = document.createElement("tr");
    for (const value of [row.reset, row.sequence, row.hash, row.position, row.operation,
      row.type, row.source, row.digest, operationTypeContext(row.type, row.protocolVersion), transferSummary(row.type, row.transfer)]) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    const positionCell = tr.cells[4];
    const link = document.createElement("a");
    link.href = operationDetailHref(row.reset, row.sequence, row.hash, row.position, row.operation);
    link.textContent = String(row.operation);
    link.setAttribute("aria-label", "Open operation " + row.operation + " in transaction " + row.hash +
      ", position " + row.position + ", ledger " + row.sequence + ", reset " + row.reset);
    positionCell.replaceChildren(link);
    const raw = rawOperationDetails(row.type, row.rawOperation);
    if (raw) {
      const context = tr.cells[8];
      if (raw.xdr === null) {
        const missing = document.createElement("p");
        missing.textContent = raw.label;
        context.append(missing);
      } else {
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = raw.label;
        const code = document.createElement("code");
        code.textContent = raw.xdr;
        details.append(summary, code);
        context.append(details);
      }
    }
    const configurationCell = document.createElement("td");
    configurationCell.textContent = configurationSummary(row.type, row.configuration);
    tr.append(configurationCell);
    const offerCell = document.createElement("td");
    offerCell.textContent = offerSummary(row.type, row.offer);
    tr.append(offerCell);
    const trustlineCell = document.createElement("td");
    trustlineCell.textContent = trustlineSummary(row.type, row.trustline);
    tr.append(trustlineCell);
    const hostCell = document.createElement("td");
    hostCell.textContent = hostFunctionSummary(row.type, row.hostFunction);
    tr.append(hostCell);
    const claimableCell = document.createElement("td");
    claimableCell.textContent = claimableBalanceSummary(row.type, row.claimableBalance);
    tr.append(claimableCell);
    const resultCell = document.createElement("td");
    resultCell.textContent = operationResultSummary(row.result);
    tr.append(resultCell);
    fragment.append(tr);
  }
  rows.replaceChildren(fragment);
  output.hidden = !page.rows.length;
  previous.disabled = pageNumber === 0;
  next.disabled = continuation === null;
  const start = pageNumber * 50 + 1;
  status.textContent = page.rows.length
    ? "Page " + (pageNumber + 1) + " · Observations " + start + "–" + (start + page.rows.length - 1) +
      " from " + selected.length + " selected index(es)." + (next.disabled ? " End of selected operation history." : "")
    : "No indexed operation observations for this selection. Missing operation vectors, account references, or asset activity details do not establish that no operations matched.";
}

function movePage(direction) {
  if (output.hidden || (direction > 0 ? continuation === null : pageNumber === 0)) return;
  if (direction > 0) cursors[++pageNumber] = continuation;
  else pageNumber--;
  renderPage();
  heading.focus();
}
previous.addEventListener("click", () => movePage(-1));
next.addEventListener("click", () => movePage(1));

form.addEventListener("submit", async event => {
  event.preventDefault();
  const focus = document.activeElement;
  const fieldset = form.querySelector("fieldset");
  clear();
  fieldset.disabled = true;
  try {
    if (!indexes) {
      const files = Array.from(input.files);
      if (!files.length || files.length > 100 ||
          files.reduce((total, file) => total + file.size, 0) > MAX_TOTAL_BYTES) {
        throw new Error("Select 1–100 search indexes totaling at most 128 MiB.");
      }
      status.textContent = "Reading local indexes…";
      const loaded = [];
      for (const file of files) {
        try { loaded.push(await readIndex(file)); }
        catch (error) { throw new Error(file.name + ": " + error.message); }
      }
      indexes = loaded;
    }
    filters = {...operationFilters(type.value, account.value), asset:assetActivityFilter(asset.value)};
    selected = indexesForReset(indexes, reset.value);
    cursors = [null];
    renderPage();
  } catch (error) {
    status.textContent = error.message || "Unable to browse operations.";
  } finally {
    fieldset.disabled = false;
    restoreFormFocus(focus, form);
  }
});
