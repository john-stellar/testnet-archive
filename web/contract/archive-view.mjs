import {decodeInvocationResult} from "../invocation/results.mjs";

function valueText(encoded) {
  if (encoded.length > 44000) return "Large value · Base64 XDR " + encoded;
  try {
    const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    const hex = bytes.toHex ? bytes.toHex() : Array.from(bytes, byte => byte.toString(16).padStart(2,"0")).join("");
    return decodeInvocationResult(hex,32768);
  } catch { return "Base64 XDR " + encoded; }
}

export function archiveArguments(row, bundle, address) {
  const preview = document.createElement("span");
  if (bundle?.coverage.contract !== address || !row.hash) return null;
  for (const invocation of row.invocationDetails.invocations) {
    const args = bundle.invocations?.[row.sequence + "/" + row.hash + "/" + invocation.position];
    if (!args?.length) continue;
    const details = document.createElement("details"), summary = document.createElement("summary");
    summary.textContent = invocation.name + " · " + args.length + (args.length === 1 ? " argument" : " arguments");
    details.append(summary);
    details.addEventListener("toggle", () => {
      if (!details.open || details.childElementCount > 1) return;
      const values = document.createElement("ol");
      values.start = 0;
      for (const arg of args) {
        const item = document.createElement("li");
        item.textContent = valueText(arg);
        values.append(item);
      }
      details.append(values);
    });
    preview.append(details);
  }
  return preview.childElementCount ? preview : null;
}

const date = seconds => Number.isSafeInteger(seconds) && seconds >= 0 && seconds <= 253402300799
  ? new Date(seconds * 1000).toISOString() : "Unavailable";

function tableRow(values) {
  const row = document.createElement("tr");
  for (const value of values) {
    const cell = document.createElement("td");
    cell.textContent = value;
    row.append(cell);
  }
  return row;
}

export function formatArchiveScope(coverage) {
  const count = (value, label) => Number.isSafeInteger(value) && value >= 0
    ? value.toLocaleString("en-US") + " " + label
    : label.charAt(0).toUpperCase() + label.slice(1) + ": unavailable";
  return count(coverage.indexed_ledgers,"archived ledgers") + " · " +
    count(coverage.indexed_transactions,"indexed transactions");
}

export function renderArchiveSnapshot(section, bundle) {
  section.hidden = !bundle;
  if (!bundle) return;
  const {coverage, contract, storage, events, versions} = bundle;
  section.querySelector("[data-archive-scope]").textContent =
    formatArchiveScope(coverage);
  const fields = [
    ["Contract", contract.contract], ["Testnet reset", coverage.reset_date],
    ["Deployed", date(contract.created)], ["Snapshot captured", coverage.captured_at_utc ?? "Unavailable"]
  ];
  const technical = [["Creator", contract.creator ?? "Unavailable"], ["Wasm SHA-256", contract.wasm ?? "Unavailable"]];
  for (const [target, entries] of [["summary",fields],["technical",technical]]) {
    const summary = section.querySelector("[data-archive-" + target + "]");
    summary.replaceChildren();
    for (const [label, value] of entries) {
      const term = document.createElement("dt"), definition = document.createElement("dd");
      term.textContent = label;
      definition.textContent = value;
      summary.append(term,definition);
    }
  }
  section.querySelector("[data-archive-storage-label]").textContent = "Captured storage (" + storage.length + ")";
  const storageRows = document.createDocumentFragment();
  for (const entry of storage) {
    storageRows.append(tableRow([valueText(entry.key),valueText(entry.value),entry.durability,
      entry.expired === true ? "Expired" : entry.expired === false ? "Live at capture" : "Unknown",
      date(entry.updated)]));
  }
  section.querySelector("[data-archive-storage]").replaceChildren(storageRows);
  for (const [name, items] of [["versions",versions],["events",events]]) {
    const target = section.querySelector("[data-archive-" + name + "]");
    target.querySelector("summary").textContent =
      (name === "versions" ? "Deployment versions" : "Indexed events") + " (" + items.length + ")";
    target.querySelector("pre").textContent = items.length ? JSON.stringify(items,null,2)
      : name === "events" ? "The snapshot contains no indexed events. See activity for ledger diagnostics."
      : "The snapshot contains no version records.";
  }
}
