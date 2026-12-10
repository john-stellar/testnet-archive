export const RECORD_TYPES = ["ledgers", "transactions", "operations", "contract_events"];
export const SUMMARY_SCHEMA = "stellar-testnet-import-totals-v1";

export function validateSummary(summary) {
  if (!summary || summary.schema !== SUMMARY_SCHEMA) throw new Error("Invalid archive summary schema.");
  if (summary.totals === null && summary.as_of === null) return summary;
  if (!summary.totals || typeof summary.totals !== "object" || Array.isArray(summary.totals) ||
      typeof summary.as_of !== "string" || !Number.isFinite(Date.parse(summary.as_of)) ||
      RECORD_TYPES.some(key => !Number.isSafeInteger(summary.totals[key]) || summary.totals[key] < 0)) {
    throw new Error("Invalid archive totals.");
  }
  return summary;
}

export async function loadSummary(fetchSummary = globalThis.fetch) {
  const response = await fetchSummary(new URL("../archive-summary.json", import.meta.url), {
    cache: "no-cache", credentials: "omit", redirect: "error"
  });
  if (!response.ok) throw new Error("Archive summary unavailable.");
  return validateSummary(await response.json());
}

export async function renderSummary(root, fetchSummary = globalThis.fetch) {
  const status = root.querySelector("#archive-totals-status");
  const fields = RECORD_TYPES.map(key => root.querySelector('[data-archive-total="' + key + '"]'));
  try {
    const summary = await loadSummary(fetchSummary);
    if (summary.totals === null) {
      status.textContent = "Imported record totals have not been published.";
      return;
    }
    fields.forEach((field, i) => {
      field.textContent = summary.totals[RECORD_TYPES[i]].toLocaleString("en-US");
    });
    status.textContent = "Archive snapshot as of " + new Date(summary.as_of).toISOString() + ".";
  } catch {
    fields.forEach(field => { field.textContent = "Unavailable"; });
    status.textContent = "Imported record totals are currently unavailable.";
  }
}

if (typeof document !== "undefined") {
  const root = document.getElementById("archive-totals");
  if (root) renderSummary(root);
}
