// Keep result tables reachable even when their contents contain no links.
const tableNames = {
  "coverage-rows":"Recorded ledger coverage by reset",
  "catalog-rows":"Individual manifests",
  "search-rows":"Matching ledger records",
  "recent-ledgers":"Recent ledgers",
  "recent-transactions":"Recent transactions",
};

export function prepareResultTables(root = document) {
  for (const wrapper of root.querySelectorAll(".table-wrap")) {
    const table = wrapper.querySelector("table");
    if (!table) continue;
    const name = table.getAttribute("aria-label") || tableNames[table.tBodies[0]?.id];
    if (!name) continue;
    wrapper.tabIndex = 0;
    wrapper.setAttribute("role", "region");
    wrapper.setAttribute("aria-label", name);
  }
}

// Disabling a fieldset may blur its focused control. Do not steal focus if
// the user has navigated somewhere else during the operation.
export function restoreFormFocus(control, form, root = document) {
  if (control && form.contains(control) && control.isConnected &&
      (root.activeElement === root.body || root.activeElement === root.documentElement)) {
    control.focus();
  }
}
