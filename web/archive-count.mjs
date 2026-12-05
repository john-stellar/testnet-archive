import {validDate} from "./manifest.mjs";

export function archivedResetCount(catalog) {
  if (catalog?.schema !== "stellar-testnet-archive-catalog-v1" ||
      !Array.isArray(catalog.resets) || !catalog.resets.every(validDate)) {
    throw new Error("Invalid archive catalog");
  }
  return new Set(catalog.resets).size;
}

export async function showArchivedResetCount(target, load = fetch) {
  try {
    const response = await load(new URL("./archive-catalog.json", import.meta.url));
    if (!response.ok) throw new Error("Archive catalog unavailable");
    target.textContent = String(archivedResetCount(await response.json()));
  } catch {
    target.textContent = "Unavailable";
  }
}

if (typeof document !== "undefined") {
  const target = document.getElementById("archived-reset-count");
  if (target) void showArchivedResetCount(target);
}
