import {prepareResultTables} from "./accessibility.mjs";
import {showCoverage} from "./hosted-coverage.mjs";
import {formatRanges} from "./coverage.mjs";

const status = document.getElementById("import-coverage-status");
const table = document.getElementById("import-coverage-table");
const rows = document.getElementById("import-coverage-rows");
prepareResultTables();

function render({state, value: resets}) {
  status.dataset.archiveState = state;
  table.hidden = state !== "ready";
  rows.replaceChildren();
  if (state !== "ready") {
    status.textContent = {
      loading: "Loading archive coverage…",
      empty: "The published snapshot contains no imported ledgers.",
      unavailable: "Imported ledger coverage is unavailable. Reload to retry.",
      error: "The archive coverage snapshot could not be read. Reload to retry."
    }[state];
    return;
  }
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
  status.textContent = "Coverage available for " + resets.length + " reset(s).";
}

void showCoverage(render);
