import {historicalDownload, shareDownload, readDownload} from "./downloads.mjs";

const el = id => document.getElementById(id);
function clear() {
  el("download-result").hidden = true;
  el("source-download").removeAttribute("href");
  el("share-download").removeAttribute("href");
  el("share-url").value = "";
  el("download-status").className = "status";
  el("download-status").textContent = "";
}
function show(record) {
  el("reset-date").value = record.reset;
  el("batch-key").value = record.key;
  el("download-range").textContent = record.reset + " · ledgers " + record.first + " – " + record.last;
  el("source-download").href = record.url;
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
attempt(() => readDownload(location.search));
