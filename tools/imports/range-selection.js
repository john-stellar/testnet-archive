"use strict";

function selectedLedgerRange(option, firstText, lastText) {
  if (!option || !option.value) throw new Error("Choose a discovered reset.");
  if (!/^[0-9]{1,10}$/.test(firstText) || !/^[0-9]{1,10}$/.test(lastText)) {
    throw new Error("Enter both inclusive ledger bounds as whole numbers.");
  }
  const first = Number(firstText);
  const last = Number(lastText);
  if (first < 2 || last > 4294967295 || first > last) {
    throw new Error("Ledger bounds must be ordered and between 2 and 4294967295.");
  }
  if (first < Number(option.dataset.first) || last > Number(option.dataset.last)) {
    throw new Error("Select a range within this reset's observed ledger bounds.");
  }
  return {reset_date: option.value, first_ledger: first, last_ledger: last};
}

function attachLedgerRangeSelection(root) {
  const reset = root.querySelector("#range-reset");
  const first = root.querySelector("#range-first");
  const last = root.querySelector("#range-last");
  const add = root.querySelector("#range-add");
  const list = root.querySelector("#range-list");
  const status = root.querySelector("#range-status");
  const output = root.querySelector("#range-draft");
  const ranges = [];
  const resolution = root.querySelector("#range-resolution");
  const resolutionStatus = root.querySelector("#range-resolution-status");
  const refreshResolution = resolution && resolutionStatus
    ? attachObjectResolution(resolution, resolutionStatus, fetch, root.querySelector("#range-estimates"), root.querySelector("#range-confirmation")) : () => {};
  function option() { return reset.options[reset.selectedIndex]; }
  function updateBounds() {
    const current = option();
    const available = Boolean(current && current.value);
    first.disabled = last.disabled = add.disabled = !available;
    first.value = last.value = "";
    status.textContent = available
      ? `Observed bounds: ${current.dataset.first}–${current.dataset.last}. Enter a range.`
      : "Choose a discovered reset.";
  }
  function render() {
    list.replaceChildren();
    for (const range of ranges) {
      const item = root.ownerDocument.createElement("li");
      const label = `${range.reset_date}: ${range.first_ledger}–${range.last_ledger}`;
      const remove = root.ownerDocument.createElement("button");
      remove.type = "button";
      remove.textContent = `Remove ${label}`;
      remove.addEventListener("click", () => {
        ranges.splice(ranges.indexOf(range), 1);
        render();
        status.textContent = `Removed ${label}.`;
        add.disabled ? reset.focus() : add.focus();
      });
      item.textContent = `${label} `;
      item.append(remove);
      const preview = root.ownerDocument.createElement("a");
      preview.href = `/admin/imports/boundary-preview/${encodeURIComponent(range.reset_date)}/${range.first_ledger}/${range.last_ledger}`;
      preview.target = "_blank";
      preview.rel = "noopener";
      preview.textContent = ` Preview whole-batch expansion for ${label} (opens in new tab)`;
      item.append(preview);
      list.append(item);
    }
    output.value = JSON.stringify(ranges);
    refreshResolution(ranges);
  }
  reset.addEventListener("change", updateBounds);
  add.addEventListener("click", () => {
    try {
      const range = selectedLedgerRange(option(), first.value, last.value);
      if (ranges.some(item => item.reset_date === range.reset_date &&
          item.first_ledger === range.first_ledger && item.last_ledger === range.last_ledger)) {
        throw new Error("That range is already selected.");
      }
      ranges.push(range);
      render();
      status.textContent = "Range added to the draft. No import has started.";
    } catch (error) {
      status.textContent = error.message;
    }
  });
  updateBounds();
  render();
}

function describeImportEstimates(plan) {
  const cost = plan.recurring_storage_cost;
  const source = "Listed source quantities are observations, not verified imports. " +
    "Full intersecting batches are counted once per reset and object key. " +
    "Uncovered intervals are excluded; missing history is not a zero-cost estimate.";
  if (!cost) return source + " Recurring storage cost estimate unavailable.";
  const scenarios = cost.scenarios.map(row =>
    row.provider + ": estimated USD " + row.monthly_usd + "/month, USD " +
    row.annual_usd + "/year (USD " + row.usd_per_unit_month + " per " +
    row.billing_unit_bytes + " bytes/month)").join("; ");
  return source + " Listed compressed bytes: " + cost.compressed_bytes +
    "; listed objects: " + cost.object_count + ". Estimated recurring object-storage costs " +
    "(rates as of " + cost.rates_as_of + "): " + scenarios + ". Assumptions: " + cost.scope +
    " A displayed zero may reflect rounding rather than a free storage tier. " +
    "Decoded size, database size, and transaction/event counts require separate verified samples; " +
    "they are not measured by this listing-only plan.";
}

// Summarize only the current resolved plan, never the unvalidated draft.
function importConfirmationLines(plan) {
  const formatRange = row => `${row.reset_date}: ${row.first_ledger.toLocaleString("en-US")}–${row.last_ledger.toLocaleString("en-US")}`;
  const count = rows => rows.reduce((total, row) => total + row.last_ledger - row.first_ledger + 1, 0);
  const coverage = [];
  for (const row of [...plan.objects].sort((a, b) =>
    a.reset_date.localeCompare(b.reset_date) || a.first_ledger - b.first_ledger || a.last_ledger - b.last_ledger)) {
    const previous = coverage[coverage.length - 1];
    if (previous && previous.reset_date === row.reset_date && row.first_ledger <= previous.last_ledger + 1) {
      previous.last_ledger = Math.max(previous.last_ledger, row.last_ledger);
    } else {
      coverage.push({reset_date: row.reset_date, first_ledger: row.first_ledger, last_ledger: row.last_ledger});
    }
  }
  const requested = count(plan.ranges);
  const missing = count(plan.missing_ranges);
  const extra = count(coverage) - (requested - missing);
  const bytes = plan.objects.every(row => Number.isSafeInteger(row.size_bytes) && row.size_bytes > 0)
    ? plan.objects.reduce((total, row) => total + BigInt(row.size_bytes), 0n).toLocaleString("en-US") + " bytes"
    : "Unavailable";
  const lines = [
    `Inventory scan: ${plan.scan_id} (latest completed scan at resolution).`,
    `Requested ledgers: ${requested.toLocaleString("en-US")} across ${plan.ranges.length} normalized range(s).`,
    ...plan.ranges.map(row => "Requested: " + formatRange(row)),
    `Whole compressed batches: ${plan.objects.length.toLocaleString("en-US")}; listed compressed size: ${bytes} (gross, not incremental storage).`,
    ...coverage.map(row => "Whole-batch coverage: " + formatRange(row)),
    `Additional ledgers outside requested ranges: ${extra.toLocaleString("en-US")}.`,
    `Requested ledgers without listed coverage: ${missing.toLocaleString("en-US")}.`,
    ...plan.missing_ranges.map(row => "Uncovered: " + formatRange(row)),
  ];
  if (plan.recurring_storage_cost) {
    const cost = plan.recurring_storage_cost;
    lines.push(`Illustrative recurring storage costs (USD; rates as of ${cost.rates_as_of}): ${cost.scope}`);
    for (const scenario of cost.scenarios) {
      lines.push(`${scenario.provider}: USD ${scenario.monthly_usd}/month; USD ${scenario.annual_usd}/year.`);
    }
  }
  if (!plan.objects.length || missing) {
    lines.push("Warning: the selection has missing source coverage. Review and adjust the selection before importing.");
  }
  lines.push("Review only: listed coverage is not verified or imported. Revalidate the plan before starting any import. No import has started.");
  return lines;
}

function renderImportConfirmation(list, lines) {
  if (!list) return;
  list.replaceChildren();
  for (const line of lines) {
    const item = list.ownerDocument.createElement("li");
    item.textContent = line;
    list.append(item);
  }
}

function attachObjectResolution(output, status, fetchPlan = fetch, estimates = null, confirmation = null) {
  let revision = 0;
  return async function refresh(ranges) {
    const current = ++revision;
    output.value = "";
    renderImportConfirmation(confirmation, []);
    if (estimates) estimates.textContent = "No current estimate.";
    if (!ranges.length) {
      status.textContent = "Add a range to resolve source objects.";
      return;
    }
    status.textContent = "Resolving against the latest completed source scan…";
    if (estimates) estimates.textContent = "Estimates pending source resolution.";
    try {
      const query = new URLSearchParams({ranges: JSON.stringify(ranges)});
      const response = await fetchPlan("/admin/imports/resolve?" + query, {
        credentials: "same-origin", cache: "no-store", redirect: "error",
        headers: {Accept: "application/json"},
      });
      const plan = await response.json();
      if (current !== revision) return;
      if (!response.ok) throw new Error(plan.error || "Resolution failed.");
      const explanation = estimates ? describeImportEstimates(plan) : "";
      if (confirmation) renderImportConfirmation(confirmation, importConfirmationLines(plan));
      output.value = JSON.stringify(plan, null, 2);
      if (estimates) estimates.textContent = explanation;
      status.textContent = plan.objects.length + " source object(s); " +
        plan.missing_ranges.length + " uncovered interval(s). No import has started.";
    } catch (error) {
      if (current !== revision) return;
      renderImportConfirmation(confirmation, []);
      status.textContent = "Source object resolution unavailable: " + error.message;
      if (estimates) estimates.textContent = "Estimates unavailable; no current resolved plan.";
    }
  };
}

const rangeRoot = document.getElementById("ledger-range-selection");
if (rangeRoot) attachLedgerRangeSelection(rangeRoot);
