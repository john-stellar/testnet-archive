import {capture, verify} from "./manifest.mjs";
const el = id => document.getElementById(id);
let downloadRecord = null;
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
}
for (const id of ["capture", "verify"]) el(id).addEventListener("input", () => clear(id));
async function run(id, action) {
  if (busy) return;
  busy = true;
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
    const result = await verify(el("verify-file").files[0], el("manifest-file").files[0],
      el("artifact-pin").value.trim(), el("manifest-pin").value.trim());
    const m = result.manifest;
    el("verify-heading").textContent = result.metadataPinned ? "Integrity and manifest pin match" : "Byte integrity matches";
    const values = [
      ["Artifact", m.artifact_name], ["Reset date (recorded)", m.reset_date],
      ["Ledger range (recorded)", m.ledger_range.first + " – " + m.ledger_range.last],
      ["Source (recorded)", m.source_uri], ["Artifact SHA-256", result.artifactHash],
      ["Manifest SHA-256", result.manifestHash],
      ["Artifact pin", result.artifactPinned ? "Matched" : "Not supplied"],
      ["Manifest pin", result.metadataPinned ? "Matched" : "Not supplied — metadata unpinned"]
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
for (const button of document.querySelectorAll("[data-copy]")) button.addEventListener("click", async () => {
  const field = el(button.dataset.copy);
  try { await navigator.clipboard.writeText(field.value); status("capture", "Hash copied.", "success"); }
  catch { field.focus(); field.select(); status("capture", "Clipboard unavailable. Copy the selected hash manually."); }
});
