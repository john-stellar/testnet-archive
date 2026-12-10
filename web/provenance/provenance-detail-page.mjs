import {parseProvenanceDetail} from "./provenance-reference.mjs";
import {historicalDownload} from "../downloads.mjs";

const title = document.getElementById("detail-title");
const status = document.getElementById("detail-status");
const content = document.getElementById("detail-content");
const fields = document.getElementById("detail-fields");
const actions = document.getElementById("detail-actions");
const limitations = document.getElementById("detail-limitations");

function render() {
  fields.replaceChildren();
  actions.replaceChildren();
  content.hidden = true;
  title.textContent = "Source provenance";
  let reference;
  try { reference = parseProvenanceDetail(location.hash); }
  catch (error) { status.textContent = error.message; return; }
  const source = historicalDownload(reference.reset, reference.key);
  title.textContent = "Source provenance · Reset " + reference.reset;
  for (const [label, value] of [
    ["Reset date", reference.reset],
    ["Original source object key", reference.key],
    ["Recorded artifact SHA-256", reference.digest],
    ["Original ledger range", source.first + "–" + source.last],
    ["Original source URI", source.url]
  ]) {
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = label;
    detail.textContent = value;
    fields.append(term, detail);
  }
  const download = document.createElement("a");
  download.href = "downloads.html?" + new URLSearchParams({reset:reference.reset,key:reference.key});
  download.textContent = "View original source download reference";
  actions.append(download);
  limitations.textContent = "This URL identifies the exact source object and a claimed digest. No artifact bytes or manifest have been loaded or checked. The original object may have changed or disappeared; use independently retained bytes and pins for verification.";
  status.textContent = "Provenance reference parsed. Evidence availability and digest match not checked.";
  content.hidden = false;
}
window.addEventListener("hashchange", render);
render();
