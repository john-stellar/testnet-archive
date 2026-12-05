import {strictManifest, validDate, validateBounds} from "./manifest.mjs";
import {resetCoverage} from "./coverage.mjs";

export function readCoverage(text) {
  const snapshot = strictManifest(text);
  if (!snapshot || snapshot.schema !== "stellar-testnet-archive-coverage-v1" ||
      !Array.isArray(snapshot.resets)) {
    throw new Error("Invalid archive coverage snapshot.");
  }
  const dates = new Set(), rows = [];
  for (const reset of snapshot.resets) {
    if (!reset || !validDate(reset.reset_date) || dates.has(reset.reset_date) ||
        !Array.isArray(reset.ranges) || !reset.ranges.length) {
      throw new Error("Invalid or duplicate reset coverage.");
    }
    dates.add(reset.reset_date);
    for (const range of reset.ranges) {
      if (!Array.isArray(range) || range.length !== 2) {
        throw new Error("Invalid imported ledger range.");
      }
      const [first, last] = range;
      validateBounds(first, last);
      rows.push({manifest: {reset_date: reset.reset_date, ledger_range: {first, last}}});
    }
  }
  return resetCoverage(rows);
}

export async function loadCoverage(fetcher = fetch) {
  const response = await fetcher("./archive-coverage.json", {
    credentials: "omit", redirect: "error", cache: "no-cache"
  });
  if (!response.ok) throw new Error("Archive coverage snapshot unavailable.");
  return readCoverage(await response.text());
}
