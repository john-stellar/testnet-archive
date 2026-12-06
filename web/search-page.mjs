import {prepareResultTables, restoreFormFocus} from "./accessibility.mjs";
import {parseQuery, readIndex, searchIndexes, indexesForReset, MAX_TOTAL_BYTES} from "./search.mjs";
import {queryFromFragment} from "./global-search.mjs";
import {createRecordNavigator} from "./record-navigation.mjs";

const form = document.getElementById("search");
const input = document.getElementById("indexes");
const query = document.getElementById("query");
const reset = document.getElementById("search-reset");
const status = document.getElementById("search-status");
const output = document.getElementById("search-output");
const rows = document.getElementById("search-rows");
let indexes = null;
prepareResultTables();
const navigator = createRecordNavigator(output, () => indexes);

function clear() {
  output.hidden = true;
  navigator.clear();
  rows.replaceChildren();
  status.textContent = "";
}
input.addEventListener("change", () => { indexes = null; clear(); });
query.addEventListener("input", clear);
reset?.addEventListener("input", clear);
try {
  const value = queryFromFragment(location.hash);
  if (value) {
    query.value = value;
    status.textContent = "Select search indexes to look up this identifier.";
  }
} catch (error) {
  status.textContent = error.message;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const previousFocus = document.activeElement;
  clear();
  const fieldset = form.querySelector("fieldset");
  fieldset.disabled = true;
  try {
    const parsed = parseQuery(query.value);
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
    const scope = reset?.value || "";
    const scopedIndexes = indexesForReset(indexes, scope);
    const matches = searchIndexes(scopedIndexes, query.value);
    const scopeLabel = scope ? " for reset " + scope : "";
    const fragment = document.createDocumentFragment();
    for (const match of matches) {
      const tr = document.createElement("tr");
      for (const value of [match.reset,
        navigator.recordButton(match.reset, match.sequence, null, String(match.sequence)),
        match.hash ? navigator.recordButton(match.reset, match.sequence, match.hash, match.hash) : (match.address || "—"),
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
    status.textContent = matches.length
      ? matches.length + " match(es) in " + scopedIndexes.length + " loaded index(es)" + scopeLabel + "."
      : scope && !scopedIndexes.length
        ? "No loaded indexes for reset " + scope + ". Other archived batches may contain this identifier."
        : "No matches in the loaded indexes" + scopeLabel + ". Other archived batches may contain this identifier.";
    if (parsed.address && scopedIndexes.some(index => index.ledgers.some(ledger =>
      !Object.hasOwn(ledger, parsed.address.startsWith("G") ? "account_addresses" : "contract_addresses")))) {
      status.textContent += " Some loaded ledgers lack address metadata; regenerate those indexes for address searches.";
    }
  } catch (error) {
    status.textContent = error.message || "Unable to search indexes.";
  } finally {
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
});
