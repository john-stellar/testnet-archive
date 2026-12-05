import {loadCoverage} from "./hosted-coverage.mjs";
import {formatRanges} from "./coverage.mjs";

const status = document.getElementById("import-coverage-status");
const table = document.getElementById("import-coverage-table");
const rows = document.getElementById("import-coverage-rows");

try {
  const resets = await loadCoverage();
  for (const reset of resets) {
    const row = document.createElement("tr");
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = reset.reset_date;
    row.append(heading);
    for (const value of [
      formatRanges(reset.covered_ranges),
      reset.covered_ledger_count.toLocaleString(),
      formatRanges(reset.missing_ranges),
      ((reset.covered_ledger_count / (reset.assessed_through - 1)) * 100).toFixed(2) + "%",
      reset.assessed_through.toLocaleString()
    ]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    rows.append(row);
  }
  table.hidden = !resets.length;
  status.textContent = resets.length
    ? "Coverage available for " + resets.length + " reset(s)."
    : "The published snapshot contains no imported ledgers.";
} catch {
  status.textContent = "Imported ledger coverage is unavailable. No valid published snapshot could be loaded.";
}
