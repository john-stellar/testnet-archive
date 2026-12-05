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
    ? attachObjectResolution(resolution, resolutionStatus) : () => {};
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

function attachObjectResolution(output, status, fetchPlan = fetch) {
  let revision = 0;
  return async function refresh(ranges) {
    const current = ++revision;
    output.value = "";
    if (!ranges.length) {
      status.textContent = "Add a range to resolve source objects.";
      return;
    }
    status.textContent = "Resolving against the latest completed source scan…";
    try {
      const query = new URLSearchParams({ranges: JSON.stringify(ranges)});
      const response = await fetchPlan("/admin/imports/resolve?" + query, {
        credentials: "same-origin", cache: "no-store", redirect: "error",
        headers: {Accept: "application/json"},
      });
      const plan = await response.json();
      if (current !== revision) return;
      if (!response.ok) throw new Error(plan.error || "Resolution failed.");
      output.value = JSON.stringify(plan, null, 2);
      status.textContent = plan.objects.length + " source object(s); " +
        plan.missing_ranges.length + " uncovered interval(s). No import has started.";
    } catch (error) {
      if (current !== revision) return;
      status.textContent = "Source object resolution unavailable: " + error.message;
    }
  };
}

const rangeRoot = document.getElementById("ledger-range-selection");
if (rangeRoot) attachLedgerRangeSelection(rangeRoot);
