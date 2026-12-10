import {parseVerificationDetail} from "../provenance/provenance-reference.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";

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
  title.textContent = "Verification evidence";
  let reference;
  try { reference = parseVerificationDetail(location.hash); }
  catch (error) { status.textContent = error.message; return; }
  title.textContent = "Verification evidence · Ledger " + reference.sequence;
  for (const [label, value] of [
    ["Reset date", reference.reset],
    ["Ledger sequence", String(reference.sequence)],
    ["Verification method", reference.type],
    ["Immutable evidence SHA-256", reference.digest ?? "Not supplied — method-scoped lookup"]
  ]) {
    const term = document.createElement("dt"), detail = document.createElement("dd");
    term.textContent = label;
    detail.textContent = value;
    fields.append(term, detail);
  }
  const ledger = document.createElement("a");
  ledger.href = ledgerDetailHref(reference.reset, reference.sequence);
  ledger.textContent = "View containing ledger observations";
  actions.append(ledger);
  limitations.textContent = "This link identifies an evidence scope, not a passing check. No verification report or original bytes were loaded. A digest is an identifier, not an independent attestation; the browser has not authenticated the checkpoint, source, ledger sequence, or consensus.";
  status.textContent = "Verification reference parsed. Verification status unavailable — no hosted evidence resolver.";
  content.hidden = false;
}
window.addEventListener("hashchange", render);
render();
