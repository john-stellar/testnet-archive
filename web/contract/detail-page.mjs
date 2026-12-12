import {createCitationView} from "../research-citation.mjs";
import {redirectCanonicalArchiveUrl} from "../canonical-redirects.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {contractDetailHref, parseContractDetail, contractRecord} from "./reference.mjs";
import {ledgerDetailHref} from "../ledger/reference.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {prepareResultTables, restoreFormFocus} from "../accessibility.mjs";
import {findPublishedContracts, loadPublishedContract} from "./published.mjs";
import {createPublishedContractView} from "./published-view.mjs";

redirectCanonicalArchiveUrl();

const el = id => document.getElementById(id);
const form = el("contract-detail-form"), input = el("contract-indexes");
const reset = el("contract-reset"), address = el("contract-address"), title = el("contract-title");
const status = el("contract-status"), detail = el("contract-detail"), rows = el("contract-rows");
const previous = el("previous-contract-ledgers"), next = el("next-contract-ledgers");
const heading = detail.querySelector("h2"), pageSize = 50;
const citation = createCitationView(title.parentElement);
let indexes = null, record = null, page = 0, loading = false;
prepareResultTables();
const publishedView = createPublishedContractView(document);
let generation = 0;

function clear() {
  generation++;
  publishedView.clear();
  citation.clear();
  el("permanent-record-link").replaceChildren();
  record = null;
  page = 0;
  title.textContent = "Contract details";
  detail.hidden = true;
  rows.replaceChildren();
  previous.disabled = next.disabled = true;
  status.textContent = "";
}

function renderPage() {
  const start = page * pageSize;
  const fragment = document.createDocumentFragment();
  for (const observation of record.observations.slice(start,start + pageSize)) {
    const tr = document.createElement("tr");
    const link = document.createElement("a");
    link.href = ledgerDetailHref(record.reset,observation.sequence);
    link.textContent = String(observation.sequence);
    for (const value of [record.reset,link,observation.transactions,observation.source,
      observation.digest,observation.verification]) {
      const td = document.createElement("td");
      if (typeof value === "object") td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  rows.replaceChildren(fragment);
  detail.hidden = !record.observations.length;
  previous.disabled = page === 0;
  next.disabled = start + pageSize >= record.observations.length;
  status.textContent = !record.indexCount
    ? "No loaded indexes for reset " + record.reset + ". Other archived batches may contain this contract."
    : record.observations.length
      ? "Observations " + (start + 1) + "–" + Math.min(start + pageSize,record.observations.length) +
        " of " + record.observations.length + " in " + record.indexCount + " selected index(es) for this reset."
      : "No contract references found in the selected indexes for this reset. Other archived batches may contain this contract.";
  if (record.missingAddressMetadata) {
    status.textContent += " " + record.missingAddressMetadata +
      " ledger observation(s) lack contract address metadata; regenerate those indexes from XDR.";
  }
}

async function loadPublishedReference(reference, current) {
  status.textContent = "Finding published contract archive…";
  try {
    const matches = await findPublishedContracts(reference.contract,reference.reset);
    if (generation !== current) return;
    if (!matches.length) {
      status.textContent = "No published contract package for this reset. Select local search indexes to load this contract.";
      return;
    }
    status.textContent = "Loading published contract archive…";
    const bundle = await loadPublishedContract(matches[0]);
    if (generation !== current) return;
    publishedView.show(bundle,matches[0]);
    status.textContent = "Loaded published contract history. Coverage is limited to the preserved archive.";
  } catch (error) {
    if (generation === current) status.textContent = "Published contract archive unavailable. " + error.message + " You may select local indexes instead.";
  }
}

function renderReference() {
  clear();
  if (!location.hash) {
    reset.value = address.value = "";
    status.textContent = "Enter a reset date and contract address, or select local search indexes." ;
    return;
  }
  try {
    const reference = parseContractDetail(location.hash);
    citation.show("contract", reference);
    reset.value = reference.reset;
    address.value = reference.contract;
    appendPermanentRecordLink(el("permanent-record-link"), contractDetailHref(reference.reset,reference.contract));
    title.textContent = "Contract " + reference.contract + " · Reset " + reference.reset;
    if (!indexes) {
      void loadPublishedReference(reference,generation);
      return;
    }
    record = contractRecord(indexes,reference.reset,reference.contract);
    renderPage();
  } catch (error) {
    reset.value = address.value = "";
    status.textContent = error.message;
  }
}

input.addEventListener("change", () => { indexes = null; clear(); });
for (const field of [reset,address]) field.addEventListener("input",clear);
document.querySelector('.skip-link[href="#main-content"]').addEventListener("click",event => {
  event.preventDefault();
  el("main-content").focus();
  el("main-content").scrollIntoView();
});
window.addEventListener("hashchange",() => {
  redirectCanonicalArchiveUrl();
  renderReference();
  title.tabIndex = -1;
  title.focus();
});
for (const [button,direction] of [[previous,-1],[next,1]]) {
  button.addEventListener("click",() => {
    if (!record || button.disabled) return;
    page += direction;
    renderPage();
    heading.focus();
  });
}

form.addEventListener("submit",async event => {
  event.preventDefault();
  if (loading) return;
  const focus = document.activeElement, fieldset = form.querySelector("fieldset");
  clear();
  loading = true;
  fieldset.disabled = true;
  try {
    const href = contractDetailHref(reset.value,address.value.trim());
    if (!indexes && input.files.length) {
      const files = Array.from(input.files);
      if (!files.length || files.length > 100 ||
          files.reduce((total,file) => total + file.size,0) > MAX_TOTAL_BYTES) {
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
    if (location.hash !== href.slice(href.indexOf("#"))) history.pushState(null,"",href);
    renderReference();
  } catch (error) {
    status.textContent = error.message || "Unable to load contract details.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(focus,form);
  }
});
renderReference();
