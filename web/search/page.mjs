import {prepareResultTables, restoreFormFocus} from "../accessibility.mjs";
import {addressField, parseQuery, readIndex, searchIndexes, indexesForReset, filterLedgers, ledgerFilter, matchingResets, MAX_TOTAL_BYTES} from "./search.mjs";
import {queryFromFragment} from "../global-search.mjs";
import {findPublishedContracts} from "../contract/published.mjs";
import {createRecordNavigator} from "../record/navigation.mjs";
import {ledgerPage} from "../ledger/listing.mjs";
import {transactionPage} from "../transaction/listing.mjs";
import {contractDetailHref} from "../contract/reference.mjs";
import {accountDetailHref} from "../account/reference.mjs";
import {resolveLedgerReference} from "../ledger/reference.mjs";

function matchAddress(match) {
  if (!match.address) return "—";
  const link = document.createElement("a");
  link.href = match.address.startsWith("C") ? contractDetailHref(match.reset,match.address) :
    accountDetailHref(match.reset,match.address);
  link.textContent = match.address;
  return link;
}

const form = document.getElementById("search");
const input = document.getElementById("indexes");
const query = document.getElementById("query");
const reset = document.getElementById("search-reset");
const ledgerFilters = document.getElementById("ledger-protocol");
const from = document.getElementById("ledger-from");
const to = document.getElementById("ledger-to");
const status = document.getElementById("search-status");
const output = document.getElementById("search-output");
const rows = document.getElementById("search-rows");
const resetSummary = document.getElementById("matching-resets");
const resetSummaryRows = document.getElementById("matching-reset-rows");
let indexes = null;
const published = document.getElementById("published-contract-results");
const publishedLinks = document.getElementById("published-contract-links");
let discovery = 0;

async function discoverPublishedContract(value, scope = "") {
  if (!published || !parseQuery(value).address?.startsWith("C")) return false;
  const generation = ++discovery;
  status.textContent = "Finding published contract archives…";
  try {
    const matches = await findPublishedContracts(value, scope);
    if (generation !== discovery) return false;
    publishedLinks.replaceChildren();
    for (const entry of matches) {
      const item = document.createElement("li"), link = document.createElement("a");
      link.href = contractDetailHref(entry.reset,entry.contract);
      link.textContent = "Contract " + entry.contract + " · Reset " + entry.reset;
      item.append(link);
      publishedLinks.append(item);
    }
    published.hidden = !matches.length;
    status.textContent = matches.length ? "Select a reset to view saved contract history." :
      "No published package matches this contract. Other retained batches may contain it; local indexes can also be searched.";
    return true;
  } catch (error) {
    if (generation === discovery) status.textContent = "Published contract lookup unavailable. You can still search local indexes. " + error.message;
    return true;
  }
}
const browse = document.getElementById("browse-ledgers");
const transactionListing = form.hasAttribute("data-transaction-listing");
const listingKind = transactionListing ? "transaction" : "ledger";
const pagination = document.getElementById(listingKind + "-pagination");
const previous = document.getElementById("previous-" + listingKind + "s");
const next = document.getElementById("next-" + listingKind + "s");
const heading = output.querySelector("h2");
const pageSize = 50;
let cursors = [], continuation = null, pageNumber = 0;
let browseIndexes = [], browseFilter = () => true, browseMissing = 0;
prepareResultTables();
const navigator = createRecordNavigator(output, () => indexes);

function clear() {
  discovery++;
  if (published) published.hidden = true;
  publishedLinks?.replaceChildren();
  output.hidden = true;
  if (resetSummary) resetSummary.hidden = true;
  resetSummaryRows?.replaceChildren();
  if (pagination) pagination.hidden = true;
  heading.textContent = transactionListing ? "Transaction observations" : "Matching ledger records";
  cursors = [];
  continuation = null;
  pageNumber = 0;
  navigator.clear();
  rows.replaceChildren();
  status.textContent = "";
}
input.addEventListener("change", () => { indexes = null; clear(); });
query.addEventListener("input", clear);
reset?.addEventListener("input", clear);
for (const field of [ledgerFilters, from, to]) field?.addEventListener("input", clear);
try {
  const value = queryFromFragment(location.hash);
  if (value) {
    query.value = value;
    status.textContent = "Select search indexes to look up this identifier.";
    if (published && parseQuery(value).address?.startsWith("C")) void discoverPublishedContract(value, reset?.value || "");
  }
} catch (error) {
  status.textContent = error.message;
}

function renderMatches(matches, showResetSummary = false) {
  if (resetSummary) {
    const groups = showResetSummary ? matchingResets(matches) : [];
    const fragment = document.createDocumentFragment();
    for (const group of groups) {
      const item = document.createElement("li");
      item.textContent = group.reset + " — " + group.observations + " observation(s) across "
        + group.ledgerCount + " distinct ledger(s)";
      fragment.append(item);
    }
    resetSummaryRows.replaceChildren(fragment);
    resetSummary.hidden = !groups.length;
  }
  const fragment = document.createDocumentFragment();
  for (const match of matches) {
    const tr = document.createElement("tr");
    for (const value of [match.reset,
      navigator.recordButton(match.reset, match.sequence, null, String(match.sequence)),
      ...(ledgerFilters ? [match.closeTime, match.protocol] : [match.hash
        ? navigator.recordButton(match.reset, match.sequence, match.hash, match.hash) : matchAddress(match)]),
      match.transactions, match.source, match.digest, match.verification]) {
      const td = document.createElement("td");
      if (typeof value === "object") td.append(value);
      else td.textContent = value;
      tr.append(td);
    }
    fragment.append(tr);
  }
  rows.replaceChildren(fragment);
  output.hidden = !matches.length;
}

function renderListingPage() {
  navigator.clear();
  const page = transactionListing
    ? transactionPage(browseIndexes, query.value.trim(), cursors[pageNumber], pageSize)
    : ledgerPage(browseIndexes, cursors[pageNumber], pageSize, browseFilter);
  continuation = page.nextCursor;
  heading.textContent = transactionListing ? "Transaction observations" : "Historical ledger observations";
  renderMatches(page.rows);
  pagination.hidden = !page.rows.length;
  previous.disabled = pageNumber === 0;
  next.disabled = continuation === null;
  const start = pageNumber * pageSize + 1;
  status.textContent = page.rows.length
    ? "Page " + (pageNumber + 1) + " · Observations " + start + "–" + (start + page.rows.length - 1)
      + " from " + browseIndexes.length + " selected index(es)." + (next.disabled ? " End of selected history." : "")
    : transactionListing
      ? "No transaction observations in the selected indexes for this search. Other archived batches may contain matches."
      : "No matching ledger observations in the selected indexes.";
  noteMissing(browseMissing);
}

function noteMissing(count) {
  if (count) status.textContent += " " + count + " potentially matching observation(s) lack required metadata; regenerate those indexes.";
}

function movePage(direction) {
  if (pagination.hidden || (direction > 0 ? continuation === null : pageNumber === 0)) return;
  if (direction > 0) cursors[++pageNumber] = continuation;
  else pageNumber--;
  renderListingPage();
  // A button may become disabled on the new page; retain a useful focus target.
  heading.tabIndex = -1;
  heading.focus();
}

previous?.addEventListener("click", () => movePage(-1));
next?.addEventListener("click", () => movePage(1));
browse?.addEventListener("click", () => loadResults(true));
form.addEventListener("submit", event => {
  event.preventDefault();
  loadResults(transactionListing);
});

async function loadResults(listing) {
  const previousFocus = document.activeElement;
  clear();
  const fieldset = form.querySelector("fieldset");
  fieldset.disabled = true;
  try {
    const parsed = ledgerFilters || transactionListing ? null : parseQuery(query.value);
    if (!indexes) {
      const files = Array.from(input.files);
      if (!files.length && parsed?.address?.startsWith("C") && published) {
        await discoverPublishedContract(parsed.address, reset?.value || "");
        return;
      }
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
    const scope = reset?.value || "";
    const scopedIndexes = indexesForReset(indexes, scope);
    const filters = ledgerFilters ? {sequence: query.value, from: from.value,
      to: to.value, protocol: ledgerFilters.value} : null;
    const filtered = filters ? filterLedgers(scopedIndexes, filters) : null;
    if (listing) {
      const classify = ledgerFilter(filters ?? {});
      browseIndexes = scopedIndexes;
      browseFilter = ledger => classify(ledger) === "match";
      browseMissing = filtered?.missing ?? 0;
      cursors = [null];
      renderListingPage();
      return;
    }
    const matches = filtered ? filtered.matches : searchIndexes(scopedIndexes, query.value);
    const scopeLabel = scope ? " for reset " + scope : "";
    // An unscoped ledger sequence is discovery, never a chosen reset.
    const ledgerReference = !listing && !transactionListing && parsed?.sequence
      ? resolveLedgerReference(scopedIndexes, parsed.sequence, scope) : null;
    renderMatches(matches, !scope && !filtered);
    const matchedResets = !scope && !filtered ? matchingResets(matches).length : 0;
    status.textContent = matches.length
      ? matches.length + " match(es) in " + scopedIndexes.length + " loaded index(es)" + scopeLabel
        + (matchedResets ? " across " + matchedResets + " matching reset(s)." : ".")
      : scope && !scopedIndexes.length
        ? "No loaded indexes for reset " + scope + ". Other archived batches may contain this identifier."
        : "No matches in the loaded indexes" + scopeLabel + ". Other archived batches may contain this identifier.";
    if (filtered && filtered.total > matches.length) {
      status.textContent += " Showing the first " + matches.length + " of " + filtered.total + " matching observations; narrow filters or browse pages.";
    }
    if (ledgerReference?.status === "ambiguous") {
      status.textContent += " Ledger " + parsed.sequence + " exists in multiple resets (" +
        ledgerReference.candidates.join(", ") +
        "). Select a reset before sharing a ledger reference; no reset was selected automatically.";
    } else if (ledgerReference?.status === "resolved") {
      status.textContent += " Canonical ledger link: ";
      const canonical = document.createElement("a");
      canonical.href = ledgerReference.href;
      canonical.textContent = "Ledger " + parsed.sequence + " · Reset " + ledgerReference.reset;
      status.append(canonical);
    }
    noteMissing(filtered?.missing);
    if (parsed?.address && scopedIndexes.some(index => index.ledgers.some(ledger =>
      !Object.hasOwn(ledger, addressField(parsed.address))))) {
      status.textContent += " Some loaded ledgers lack address metadata; regenerate those indexes for address searches.";
    }
  } catch (error) {
    status.textContent = error.message || "Unable to search indexes.";
  } finally {
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
}
