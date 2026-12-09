import {createCitationView} from "./research-citation.mjs";
import {redirectCanonicalArchiveUrl} from "./canonical-redirects.mjs";
import {historicalDownload, shareDownload, readDownload, retainedDownloadHref} from "./downloads.mjs";

import {checkUpstream, availabilityLabel} from "./data-availability.mjs";

redirectCanonicalArchiveUrl();

const el = id => document.getElementById(id);
const citation = createCitationView(el("download-result"));
let current = null;
let generation = 0;
function clear() {
  citation.clear();
  generation++;
  current = null;
  el("check-upstream").disabled = false;
  el("upstream-status").textContent = availabilityLabel.unknown;
  el("download-result").hidden = true;
  el("source-download").removeAttribute("href");
  el("retained-download").removeAttribute("href");
  el("share-download").removeAttribute("href");
  el("share-url").value = "";
  el("download-status").className = "status";
  el("download-status").textContent = "";
}
function show(record) {
  citation.show("batch", record);
  current = record;
  el("reset-date").value = record.reset;
  el("batch-key").value = record.key;
  el("download-range").textContent = record.reset + " · ledgers " + record.first + " – " + record.last;
  el("source-download").href = record.url;
  el("retained-download").href = retainedDownloadHref(location.href, record.reset, record.key);
  el("share-download").href = shareDownload(location.href, record.reset, record.key);
  el("share-url").value = el("share-download").href;
  el("download-result").hidden = false;
  el("download-status").className = "status success";
  el("download-status").textContent = "Download links ready.";
}
function attempt(action) {
  clear();
  try { const record = action(); if (record) show(record); }
  catch (error) {
    el("download-status").className = "status error";
    el("download-status").textContent = error.message;
  }
}
el("download-form").addEventListener("input", clear);
el("download-form").addEventListener("submit", event => {
  event.preventDefault();
  attempt(() => historicalDownload(el("reset-date").value, el("batch-key").value.trim()));
});
el("check-upstream").addEventListener("click", async () => {
  if (!current) return;
  const token = ++generation;
  const record = current;
  el("check-upstream").disabled = true;
  el("upstream-status").textContent = "Checking upstream…";
  const result = await checkUpstream(record.reset, record.key);
  if (token !== generation) return;
  el("upstream-status").textContent = availabilityLabel[result.state] + " · Checked " + result.checkedAt;
  el("check-upstream").disabled = false;
});
attempt(() => readDownload(location.search));
