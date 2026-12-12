import {archiveArguments, renderArchiveSnapshot} from "./archive-view.mjs";
import {contractActivityPage, contractArgumentSummary, contractInvocationSummary, contractReferenceStatus} from "./activity.mjs";
import {contractStorageSummary} from "./storage.mjs";
import {contractEventSummary} from "./events.mjs";
import {contractLifecycleSummary} from "./lifecycle.mjs";
import {formatCloseTime} from "../search/search.mjs";
import {createRecordNavigator} from "../record/navigation.mjs";
import {publishedArchiveUrl} from "./published.mjs";

export function createPublishedContractView(doc) {
  const el = id => doc.getElementById(id);
  const snapshot = el("contract-archive-snapshot"), output = el("published-contract-activity");
  const rows = el("published-contract-rows"), previous = el("published-contract-previous"), next = el("published-contract-next");
  const heading = output.querySelector("h2");
  let bundle = null, cursors = [], position = 0, continuation = null;
  const navigator = createRecordNavigator(output, () => bundle?.indexes ?? []);
  function clear() {
    bundle = null;
    renderArchiveSnapshot(snapshot,null);
    output.hidden = true;
    rows.replaceChildren();
    navigator.clear();
    previous.disabled = next.disabled = true;
  }
  function render() {
    navigator.clear();
    const address = bundle.coverage.contract;
    const result = contractActivityPage(bundle.indexes,address,cursors[position]);
    const fragment = doc.createDocumentFragment();
    for (const row of result.rows) {
      const tr = doc.createElement("tr"), ledger = doc.createElement("div");
      ledger.append(navigator.recordButton(row.reset,row.sequence,null,String(row.sequence)));
      if (row.closeTime !== undefined) {
        const time = doc.createElement("div");
        time.className = "hint";
        time.textContent = formatCloseTime(row.closeTime);
        ledger.append(time);
      }
      const values = [ledger,row.hash ? navigator.recordButton(row.reset,row.sequence,row.hash,row.hash) : "—",
        contractReferenceStatus(row), contractInvocationSummary(row), archiveArguments(row,bundle,address) ?? contractArgumentSummary(row),
        contractStorageSummary(row), contractEventSummary(row), contractLifecycleSummary(row)];
      for (const value of values) {
        const td = doc.createElement("td");
        if (typeof value === "object") td.append(value);
        else td.textContent = value;
        tr.append(td);
      }
      fragment.append(tr);
    }
    rows.replaceChildren(fragment);
    continuation = result.nextCursor;
    previous.disabled = position === 0;
    next.disabled = continuation === null;
    el("published-contract-page").textContent = "Activity page " + (position + 1) + " · " + result.rows.length + " observations";
  }
  previous.addEventListener("click", () => {
    if (!bundle || previous.disabled) return;
    position--;
    render();
    heading.focus();
  });
  next.addEventListener("click", () => {
    if (!bundle || next.disabled) return;
    cursors[++position] = continuation;
    render();
    heading.focus();
  });
  return {clear, show(value,entry) {
    clear();
    bundle = value;
    cursors = [null];
    position = 0;
    renderArchiveSnapshot(snapshot,bundle);
    el("published-contract-download").href = publishedArchiveUrl(entry).href;
    output.hidden = false;
    render();
  }};
}
