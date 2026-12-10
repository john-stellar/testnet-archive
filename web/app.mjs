import {prepareResultTables, restoreFormFocus} from "./accessibility.mjs";
import {capture, inspectRecord} from "./manifest.mjs";
import {createVerificationEvidence} from "./verification/verification-evidence.mjs";
import {verificationProvenance} from "./verification/verification-provenance.mjs";
import {resetCoverage, formatRanges} from "./coverage/coverage.mjs";
import {readCheckpointReport} from "./checkpoint-report.mjs";
const el = id => document.getElementById(id);
prepareResultTables();
let downloadRecord = null;
let verificationEvidence = null;
let catalogRecord = null;
let busy = false;
function status(id, message, kind = "") {
  const target = el(id + "-status");
  target.textContent = message;
  target.className = "status " + kind;
}
function clear(id) {
  el(id + "-output").hidden = true;
  status(id, "");
  if (id === "capture") downloadRecord = null;
  if (id === "verify") verificationEvidence = null;
  if (id === "catalog") catalogRecord = null;
}
for (const id of ["capture", "verify", "catalog"]) el(id).addEventListener("input", () => clear(id));
async function run(id, action) {
  if (busy) return;
  busy = true;
  const previousFocus = document.activeElement;
  clear(id);
  for (const fieldset of document.querySelectorAll("fieldset")) fieldset.disabled = true;
  for (const button of document.querySelectorAll(".result button")) button.disabled = true;
  status(id, "Reading and hashing local files…");
  try { await action(); }
  catch (error) { status(id, error.message || "Unable to process files.", "error"); }
  finally {
    busy = false;
    for (const fieldset of document.querySelectorAll("fieldset")) fieldset.disabled = false;
    for (const button of document.querySelectorAll(".result button")) button.disabled = false;
    restoreFormFocus(previousFocus, el(id));
  }
}
el("capture").addEventListener("submit", event => {
  event.preventDefault();
  run("capture", async () => {
    downloadRecord = await capture(el("capture-file").files[0], el("reset").value,
      el("source").value.trim(), Number(el("first").value), Number(el("last").value));
    el("capture-artifact-hash").value = downloadRecord.manifest.artifact_sha256;
    el("capture-manifest-hash").value = downloadRecord.manifestHash;
    el("capture-output").hidden = false;
    status("capture", "Manifest generated successfully.", "success");
  });
});
el("verify").addEventListener("submit", event => {
  event.preventDefault();
  run("verify", async () => {
    verificationEvidence = await createVerificationEvidence(el("verify-file").files[0], el("manifest-file").files[0],
      el("artifact-pin").value.trim(), el("manifest-pin").value.trim());
    const result = verificationEvidence.report;
    const m = result.manifest;
    el("verify-heading").textContent = result.metadataPinned ? "Integrity and manifest pin match" : "Byte integrity matches";
    const values = [
      ["Artifact", m.artifact_name], ["Reset date (recorded)", m.reset_date],
      ["Ledger range (recorded)", m.ledger_range.first + " – " + m.ledger_range.last],
      ["Source (recorded)", m.source_uri], ["Artifact SHA-256", result.artifactHash],
      ["Manifest SHA-256", result.manifestHash],
      ["Artifact pin", result.artifactPinned ? "Matched" : "Not supplied"],
      ["Manifest pin", result.metadataPinned ? "Matched" : "Not supplied — metadata unpinned"],
      ["Verification algorithm", result.verification_provenance.algorithm],
      ["Verifier version", result.verification_provenance.verifier_version],
      ["Browser version (reported)", result.verification_provenance.software_versions.browser_reported
        ?.map(({brand, version}) => brand + " " + version).join(", ") || "Unavailable"],
      ["Web Crypto implementation version", "Unavailable"]
    ];
    el("details").replaceChildren(...values.flatMap(([label,value]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label; dd.textContent = value; return [dt,dd];
    }));
    el("verify-output").hidden = false;
    status("verify", "The export matches its manifest. Consensus authenticity is not checked.", "success");
  });
});
el("download").addEventListener("click", () => {
  if (!downloadRecord) return;
  const url = URL.createObjectURL(new Blob([downloadRecord.json], {type:"application/json"}));
  const a = document.createElement("a");
  a.href = url; a.download = downloadRecord.manifest.artifact_name + ".backref.json";
  a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
for (const button of document.querySelectorAll("[data-copy]")) {
  const label = document.querySelector(`label[for="${button.dataset.copy}"]`);
  if (label) button.setAttribute("aria-label", "Copy " + label.textContent);
  button.addEventListener("click", async () => {
    const field = el(button.dataset.copy);
    try { await navigator.clipboard.writeText(field.value); status("capture", "Hash copied.", "success"); }
    catch { field.focus(); field.select(); status("capture", "Clipboard unavailable. Copy the selected hash manually."); }
  });
}

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function saveJson(record, name) {
  saveBlob(new Blob([JSON.stringify(record, null, 2) + "\n"], {type:"application/json"}), name);
}
el("verify-download").addEventListener("click", () => {
  if (verificationEvidence) saveJson(verificationEvidence.report, "verification-report.json");
});
el("evidence-download").addEventListener("click", () => {
  if (!verificationEvidence) return;
  try {
    saveBlob(verificationEvidence.packageBlob(), "byte-verification-evidence.zip");
  } catch (error) {
    status("verify", error.message || "Unable to package evidence.", "error");
  }
});
el("catalog").addEventListener("submit", event => {
  event.preventDefault();
  run("catalog", async () => {
    const files = Array.from(el("catalog-files").files);
    if (files.length > 100) throw new Error("Select at most 100 manifests.");
    const artifacts = Array.from(el("catalog-artifacts").files);
    if (artifacts.length > 100) throw new Error("Select at most 100 exports.");
    const rows = [];
    for (const file of files) {
      status("catalog", "Inspecting " + (rows.length + 1) + " of " + files.length + "…");
      rows.push(await inspectRecord(file, artifacts));
    }
    const valid = rows.filter(row => row.manifest);
    const resets = resetCoverage(rows);
    el("catalog-summary").textContent = valid.length + " valid metadata records · " + resets.length + " reset dates · " + (rows.length - valid.length) + " invalid";
    el("coverage-empty").hidden = resets.length !== 0;
    el("coverage-table").hidden = resets.length === 0;
    el("coverage-rows").replaceChildren(...resets.map(reset => {
      const tr = document.createElement("tr");
      const heading = document.createElement("th");
      heading.scope = "row";
      heading.textContent = reset.reset_date;
      tr.append(heading);
      for (const value of [formatRanges(reset.covered_ranges),
        reset.covered_ledger_count + " of " + (reset.assessed_through - 1),
        formatRanges(reset.missing_ranges)]) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.append(td);
      }
      return tr;
    }));
    el("catalog-rows").replaceChildren(...rows.map(row => {
      const tr = document.createElement("tr");
      const m = row.manifest;
      for (const value of [row.name, m?.reset_date || "—",
        m ? m.ledger_range.first + " – " + m.ledger_range.last : "—", row.error || row.status,
        row.verification_error ? row.verification + ": " + row.verification_error : row.verification,
        "Not checked", "Not checked"]) {
        const td = document.createElement("td"); td.textContent = value; tr.append(td);
      }
      return tr;
    }));
    catalogRecord = {schema:"stellar-testnet-catalog-v1", inspected_at_utc:new Date().toISOString(),
      scope:"Metadata format and optional unpinned artifact byte integrity only; no ledger decoding or consensus verification.",
      verification_provenance:verificationProvenance(), rows, resets};
    el("catalog-output").hidden = false;
    status("catalog", "Inspection complete. See each record for its byte-integrity result; independent pins and consensus were not checked.");
  });
});
el("catalog-download").addEventListener("click", () => {
  if (catalogRecord) saveJson(catalogRecord, "manifest-collection.json");
});

el("checkpoint").addEventListener("input", () => {
  clear("checkpoint");
  status("checkpoint", "Not checked — no checkpoint report inspected.");
});
el("checkpoint").addEventListener("submit", event => {
  event.preventDefault();
  run("checkpoint", async () => {
    const report = await readCheckpointReport(el("checkpoint-file").files[0]);
    el("checkpoint-details").replaceChildren(...report.rows.flatMap(([label, value]) => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label; dd.textContent = value; return [dt, dd];
    }));
    el("checkpoint-limitation").textContent = report.limitation;
    el("checkpoint-output").hidden = false;
    status("checkpoint", report.status);
  });
});
