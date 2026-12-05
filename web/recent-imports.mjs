import {prepareResultTables} from "./accessibility.mjs";
import {strictManifest, validDate, validateBounds} from "./manifest.mjs";

const LIMIT = 10;
const MAX_BYTES = 64 * 1024;

export function validateRecentImports(feed) {
  if (!feed || feed.schema !== "stellar-testnet-recent-imports-v1") {
    throw new Error("Invalid recent import feed.");
  }
  for (const [name, transaction] of [["ledgers", false], ["transactions", true]]) {
    const rows = feed[name];
    if (!Array.isArray(rows) || rows.length > LIMIT) throw new Error("Invalid recent import rows.");
    const seen = new Set();
    let previous = "";
    for (const row of rows) {
      if (!row || !validDate(row.reset_date)) throw new Error("Invalid reset date.");
      validateBounds(row.sequence, row.sequence);
      const captured = row.captured_at_utc;
      if (typeof captured !== "string" ||
          !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(captured) ||
          !Number.isFinite(Date.parse(captured)) || new Date(captured).toISOString() !== captured ||
          (previous && captured > previous)) throw new Error("Invalid capture time or order.");
      previous = captured;
      if (transaction ? typeof row.hash !== "string" || !/^[a-f0-9]{64}$/.test(row.hash) :
          !Number.isSafeInteger(row.transaction_count) || row.transaction_count < 0) {
        throw new Error("Invalid recent import record.");
      }
      const key = row.reset_date + ":" + row.sequence + (transaction ? ":" + row.hash : "");
      if (seen.has(key)) throw new Error("Duplicate recent import record.");
      seen.add(key);
    }
  }
  if (!feed.ledgers.length && feed.transactions.length) throw new Error("Missing recent ledgers.");
  return feed;
}

export async function loadRecentImports(fetcher = fetch) {
  const response = await fetcher("./recent-imports.json", {
    credentials: "omit", redirect: "error", cache: "no-cache"
  });
  if (!response.ok) throw new Error("Recent import feed unavailable.");
  const type = response.headers.get("content-type") || "";
  if (!/^application\/json(?:;|$)/i.test(type)) throw new Error("Invalid feed content type.");
  const source = await response.text();
  if (new TextEncoder().encode(source).length > MAX_BYTES) throw new Error("Recent import feed too large.");
  return validateRecentImports(strictManifest(source));
}

async function showRecentImports() {
  const el = id => document.getElementById(id);
  const render = (id, rows, value) => {
    el(id).replaceChildren(...rows.map(row => {
      const tr = document.createElement("tr");
      for (const field of [row.reset_date, row.sequence, value(row), row.captured_at_utc]) {
        const td = document.createElement("td");
        td.textContent = field;
        tr.append(td);
      }
      return tr;
    }));
  };
  try {
    const feed = await loadRecentImports();
    render("recent-ledgers", feed.ledgers, row => row.transaction_count);
    render("recent-transactions", feed.transactions, row => row.hash);
    el("recent-tables").hidden = !feed.ledgers.length;
    el("recent-no-transactions").hidden = !!feed.transactions.length;
    el("recent-transaction-table").hidden = !feed.transactions.length;
    el("recent-status").textContent = feed.ledgers.length ?
      "Showing up to 10 ledgers and 10 transactions from published captures." :
      "The published recent import feed contains no ledger records.";
  } catch {
    el("recent-status").textContent = "Recent import activity is unavailable. No hosted records were loaded.";
  }
}

if (typeof document !== "undefined") {
  prepareResultTables();
  showRecentImports();
}
