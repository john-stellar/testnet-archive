import {archivedResetCount} from "./archive/archive-count.mjs";

export function importedResetDates(catalog) {
  archivedResetCount(catalog);
  return [...new Set(catalog.resets)].sort();
}

export async function showImportedResets(status, list, load = fetch, createItem = date => {
  const item = document.createElement("li");
  item.textContent = date;
  return item;
}) {
  list.replaceChildren();
  try {
    const response = await load(new URL("./archive-catalog.json", import.meta.url));
    if (!response.ok) throw new Error("Archive catalog unavailable");
    const dates = importedResetDates(await response.json());
    list.replaceChildren(...dates.map(createItem));
    status.textContent = dates.length ? "Reset dates in the published archive catalog." : "No imported resets in the published archive catalog.";
  } catch {
    status.textContent = "Archive catalog unavailable.";
  }
}

if (typeof document !== "undefined") {
  const status = document.getElementById("imported-reset-status");
  const list = document.getElementById("imported-reset-list");
  if (status && list) void showImportedResets(status, list);
}
