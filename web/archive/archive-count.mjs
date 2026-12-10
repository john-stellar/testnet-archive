import {validDate} from "../manifest.mjs";
import {loadArchiveState} from "./archive-state.mjs";

export function archivedResetCount(catalog) {
  if (catalog?.schema !== "stellar-testnet-archive-catalog-v1" ||
      !Array.isArray(catalog.resets) || !catalog.resets.every(validDate)) {
    throw new Error("Invalid archive catalog");
  }
  return new Set(catalog.resets).size;
}

export async function showArchivedResetCount(target, load = fetch) {
  return loadArchiveState(new URL("../archive-catalog.json", import.meta.url), {
    load,
    parse: archivedResetCount,
    isEmpty: count => count === 0,
    render: ({state, value}) => {
      const messages = {
        loading: "Loading archive catalog…",
        empty: "0 — No archived resets yet.",
        unavailable: "Unavailable — Archive catalog could not be reached. Reload to retry.",
        error: "Error — Archive catalog could not be read. Reload to retry.",
        ready: String(value)
      };
      target.dataset.archiveState = state;
      target.textContent = messages[state];
    }
  });
}

if (typeof document !== "undefined") {
  const target = document.getElementById("archived-reset-count");
  if (target) void showArchivedResetCount(target);
}
