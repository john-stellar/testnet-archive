import {accountLifecycleSummary} from "./account-lifecycle.mjs";
import {accountDetailHref, parseAccountDetail, accountRecord, accountCoverageMessage} from "./account-reference.mjs";
import {ledgerDetailHref} from "./ledger-reference.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "./search.mjs";
import {prepareResultTables, restoreFormFocus} from "./accessibility.mjs";
import {createAccountMarketView} from "./account-market-activity.mjs";

const el = id => document.getElementById(id);
const form = el("account-detail-form"), input = el("account-indexes");
const reset = el("account-reset"), address = el("account-address"), title = el("account-title");
const status = el("account-status"), detail = el("account-detail"), rows = el("account-rows");
const previous = el("previous-account-ledgers"), next = el("next-account-ledgers");
const heading = detail.querySelector("h2"), pageSize = 50;
const coverage = el("account-coverage");
let indexes = null, record = null, page = 0, loading = false;
prepareResultTables();
const market = createAccountMarketView(el("account-market"));

function clear() {
  market.clear();
  record = null;
  page = 0;
  title.textContent = "Account details";
  detail.hidden = true;
  rows.replaceChildren();
  previous.disabled = next.disabled = true;
  status.textContent = "";
  coverage.textContent = "History unavailable — select local indexes for the requested reset.";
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
      observation.digest,observation.verification,accountLifecycleSummary(observation.lifecycle,record.account)]) {
      const td = document.createElement("td");
      if (typeof value === "object") td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  rows.replaceChildren(fragment);
  detail.hidden = !record.observations.length;
  coverage.textContent = accountCoverageMessage(record.coverage);
  previous.disabled = page === 0;
  next.disabled = start + pageSize >= record.observations.length;
  status.textContent = !record.indexCount
    ? "No loaded indexes for reset " + record.reset + ". Other archived batches may contain this account."
    : record.observations.length
      ? "Observations " + (start + 1) + "–" + Math.min(start + pageSize,record.observations.length) +
        " of " + record.observations.length + " in " + record.indexCount + " selected index(es) for this reset."
      : record.coverage.searchableLedgers
        ? "No account references found in searchable selected ledgers for this reset. Other archived batches may contain this account."
        : "Account references unavailable in the selected indexes for this reset.";
  if (record.missingLifecycleMetadata) {
    status.textContent += " " + record.missingLifecycleMetadata +
      " ledger observation(s) lack lifecycle metadata; regenerate those indexes from XDR.";
  }
  if (record.missingAddressMetadata) {
    status.textContent += " " + record.missingAddressMetadata +
      " ledger observation(s) lack account address metadata; regenerate those indexes from XDR.";
  }
}

function renderReference() {
  clear();
  if (!location.hash) {
    reset.value = address.value = "";
    status.textContent = "Select a reset date, account address, and local search indexes.";
    return;
  }
  try {
    const reference = parseAccountDetail(location.hash);
    reset.value = reference.reset;
    address.value = reference.account;
    title.textContent = "Account " + reference.account + " · Reset " + reference.reset;
    if (!indexes) {
      status.textContent = "Select local search indexes to load this account.";
      return;
    }
    record = accountRecord(indexes,reference.reset,reference.account);
    renderPage();
    market.load(indexes,reference.reset,reference.account);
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
    const href = accountDetailHref(reset.value,address.value.trim());
    if (!indexes) {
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
    status.textContent = error.message || "Unable to load account details.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(focus,form);
  }
});
renderReference();
