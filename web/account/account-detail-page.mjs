import {createCitationView} from "../research-citation.mjs";
import {redirectCanonicalArchiveUrl} from "../canonical-redirects.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {accountLifecycleSummary} from "./account-lifecycle.mjs";
import {accountDetailHref, parseAccountDetail, accountRecord, accountCoverageMessage} from "./account-reference.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {accountBalanceRecord, balanceChangeDetails} from "./account-balance-changes.mjs";
import {accountConfigurationRecord, configurationChangeSummary} from "./account-configuration-changes.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {prepareResultTables, restoreFormFocus} from "../accessibility.mjs";
import {createAccountMarketView} from "./account-market-activity.mjs";

redirectCanonicalArchiveUrl();

const el = id => document.getElementById(id);
const form = el("account-detail-form"), input = el("account-indexes");
const reset = el("account-reset"), address = el("account-address"), title = el("account-title");
const status = el("account-status"), detail = el("account-detail"), rows = el("account-rows");
const previous = el("previous-account-ledgers"), next = el("next-account-ledgers");
const heading = detail.querySelector("h2"), pageSize = 50;
const citation = createCitationView(title.parentElement);
const coverage = el("account-coverage");
let indexes = null, record = null, page = 0, loading = false;
const config = el("account-configuration-history"), configRows = el("account-configuration-rows");
const configStatus = el("account-configuration-status");
const configPrevious = el("previous-account-configuration"), configNext = el("next-account-configuration");
let configRecord = null, configPage = 0;
const balanceDetail = el("account-balance-detail"), balanceStatus = el("account-balance-status");
const balanceRows = el("account-balance-rows"), balancePrevious = el("previous-account-balances");
const balanceNext = el("next-account-balances");
let balances = null, balancePage = 0;
prepareResultTables();
const market = createAccountMarketView(el("account-market"));
function renderConfiguration() {
  const start = configPage * pageSize, fragment = document.createDocumentFragment();
  for (const row of configRecord.rows.slice(start, start + pageSize)) {
    const tr = document.createElement("tr"), link = document.createElement("a");
    link.href = ledgerDetailHref(record.reset, row.sequence);
    link.textContent = String(row.sequence);
    const position = row.scope + (row.operation_index === null ? "" : " " + row.operation_index) +
      " · stream " + row.stream_index + ", change " + row.change_index;
    for (const value of [link, row.transaction_hash ?? "—", position,
      configurationChangeSummary(row), row.source, row.digest]) {
      const td = document.createElement("td");
      if (typeof value === "object") td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  configRows.replaceChildren(fragment);
  config.hidden = false;
  configPrevious.disabled = configPage === 0;
  configNext.disabled = start + pageSize >= configRecord.rows.length;
  configStatus.textContent = configRecord.muxed
    ? "Muxed addresses do not have independent signer or account configuration. Select the underlying G address."
    : configRecord.rows.length
      ? "Observations " + (start + 1) + "–" + Math.min(start + pageSize, configRecord.rows.length) +
        " of " + configRecord.rows.length + " in selected indexes."
      : "No matching recorded configuration observations in selected indexes. Other batches may contain changes.";
  if (configRecord.missing) configStatus.textContent += " " + configRecord.missing +
    " ledger observation(s) lack configuration metadata; regenerate those indexes from XDR.";
}

for (const [button, direction] of [[configPrevious, -1], [configNext, 1]]) {
  button.addEventListener("click", () => {
    if (!configRecord || button.disabled) return;
    configPage += direction;
    renderConfiguration();
    config.querySelector("h2").focus();
  });
}


function clear() {
  citation.clear();
  el("permanent-record-link").replaceChildren();
  market.clear();
  balances = null;
  balancePage = 0;
  balanceDetail.hidden = true;
  balanceRows.replaceChildren();
  balanceStatus.textContent = "";
  balancePrevious.disabled = balanceNext.disabled = true;
  record = null;
  page = 0;
  configRecord = null;
  configPage = 0;
  config.hidden = true;
  configRows.replaceChildren();
  configStatus.textContent = "";
  configPrevious.disabled = configNext.disabled = true;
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

function renderBalancePage() {
  const start = balancePage * pageSize;
  const fragment = document.createDocumentFragment();
  for (const observation of balances.rows.slice(start,start + pageSize)) {
    const tr = document.createElement("tr"), ledger = document.createElement("td");
    const link = document.createElement("a");
    link.href = ledgerDetailHref(record.reset,observation.sequence);
    link.textContent = String(observation.sequence);
    ledger.append(link);
    tr.append(ledger);
    for (const value of balanceChangeDetails(observation)) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  balanceRows.replaceChildren(fragment);
  balanceDetail.hidden = false;
  balancePrevious.disabled = balancePage === 0;
  balanceNext.disabled = start + pageSize >= balances.rows.length;
  balanceStatus.textContent = balances.muxed
    ? "Muxed addresses do not have independent balance or trustline entries. Use the underlying G account."
    : balances.rows.length
      ? "Changes " + (start + 1) + "–" + Math.min(start + pageSize,balances.rows.length) +
        " of " + balances.rows.length + " preview rows (" + balances.count + " recorded mutations)."
      : "No recorded balance or trustline changes in the selected indexes for this reset.";
  if (balances.missing) balanceStatus.textContent += " " + balances.missing +
    " ledger observation(s) lack balance-change metadata; regenerate those indexes from XDR.";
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
    citation.show("account", reference);
    reset.value = reference.reset;
    address.value = reference.account;
    appendPermanentRecordLink(el("permanent-record-link"), accountDetailHref(reference.reset,reference.account));
    title.textContent = "Account " + reference.account + " · Reset " + reference.reset;
    if (!indexes) {
      status.textContent = "Select local search indexes to load this account.";
      return;
    }
    record = accountRecord(indexes,reference.reset,reference.account);
    configRecord = accountConfigurationRecord(indexes,reference.reset,reference.account);
    market.load(indexes,reference.reset,reference.account);
    renderPage();
    renderConfiguration();
    balances = accountBalanceRecord(indexes,reference.reset,reference.account);
    renderBalancePage();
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

for (const [button,direction] of [[balancePrevious,-1],[balanceNext,1]]) {
  button.addEventListener("click",() => {
    if (!balances || button.disabled) return;
    balancePage += direction;
    renderBalancePage();
    balanceDetail.querySelector("h2").focus();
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
