"use strict";

const batchStorageKey = "stellar-archive-batch-draft-v1";
const maxSelectedBatches = 1000;

function batchIdentity(batch) {
  return JSON.stringify([batch.reset_date, batch.object_key]);
}

function validBatch(batch) {
  return batch && /^\d{4}-\d{2}-\d{2}$/.test(batch.reset_date) &&
    typeof batch.object_key === "string" && typeof batch.relative_key === "string" &&
    batch.relative_key.length > 0 && batch.relative_key.length <= 128 &&
    batch.object_key === "v1.1/stellar/ledgers/testnet/" + batch.reset_date + "/" + batch.relative_key;
}

function readBatchDraft(storage, scan) {
  try {
    const saved = JSON.parse(storage.getItem(batchStorageKey));
    if (!saved || saved.scan_id !== scan || !Array.isArray(saved.batches)) return [];
    const unique = new Map();
    for (const batch of saved.batches.slice(0, maxSelectedBatches)) {
      if (validBatch(batch)) unique.set(batchIdentity(batch), {
        reset_date: batch.reset_date, object_key: batch.object_key, relative_key: batch.relative_key
      });
    }
    return [...unique.values()];
  } catch {
    return [];
  }
}

function attachBatchSelection(root, storage) {
  const scan = root.dataset.scan;
  const page = root.ownerDocument;
  const boxes = [...page.querySelectorAll("input[data-batch]")];
  const list = root.querySelector("#batch-selected");
  const clear = root.querySelector("#batch-clear");
  const status = root.querySelector("#batch-status");
  const output = root.querySelector("#batch-draft");
  const selected = new Map(readBatchDraft(storage, scan).map(batch => [batchIdentity(batch), batch]));

  function render(message = "") {
    const draft = {scan_id: scan, batches: [...selected.values()]};
    output.value = JSON.stringify(draft, null, 2);
    list.replaceChildren();
    for (const batch of draft.batches) {
      const item = page.createElement("li");
      const button = page.createElement("button");
      button.type = "button";
      const label = batch.reset_date + " / " + batch.relative_key;
      item.textContent = label + " ";
      button.textContent = "Remove " + label;
      button.addEventListener("click", () => {
        selected.delete(batchIdentity(batch));
        render("Batch removed. ");
        output.focus();
      });
      item.append(button);
      list.append(item);
    }
    for (const box of boxes) {
      const batch = JSON.parse(box.dataset.batch);
      box.disabled = !validBatch(batch);
      box.checked = selected.has(batchIdentity(batch));
    }
    clear.disabled = selected.size === 0;
    let note = "";
    try {
      storage.setItem(batchStorageKey, JSON.stringify(draft));
    } catch {
      note = " Browser storage unavailable; draft lasts only on this page.";
    }
    status.textContent = message + selected.size + " batch(es) selected. No import has started." + note;
  }
  for (const box of boxes) {
    box.addEventListener("change", () => {
      const batch = JSON.parse(box.dataset.batch);
      if (!validBatch(batch)) return;
      const identity = batchIdentity(batch);
      if (!box.checked) selected.delete(identity);
      else if (selected.size < maxSelectedBatches || selected.has(identity)) selected.set(identity, batch);
      else return render("Selection limit reached (1000 batches). ");
      render();
    });
  }
  clear.addEventListener("click", () => {
    selected.clear();
    render("Selection cleared. ");
    output.focus();
  });
  render();
}

if (typeof document !== "undefined") {
  const root = document.getElementById("batch-draft-root");
  if (root) {
    let storage;
    try { storage = window.sessionStorage; } catch { storage = null; }
    attachBatchSelection(root, storage);
  }
}
