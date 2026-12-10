import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

const script = readFileSync(new URL("../../tools/imports/import-range-selection.js", import.meta.url), "utf8");
const context = {document: {getElementById: () => null}, URLSearchParams};
runInNewContext(script, context);
const range = (reset_date, first_ledger, last_ledger) => ({reset_date, first_ledger, last_ledger});
const a = "2025-06-18", b = "2025-12-18";
const plan = {
  scan_id: 42,
  ranges: [range(a, 5, 10), range(a, 15, 20), range(b, 5, 10)],
  objects: [
    {...range(a, 2, 12), size_bytes: 100},
    {...range(a, 8, 17), size_bytes: 200},
    {...range(b, 2, 12), size_bytes: 300},
  ],
  missing_ranges: [range(a, 18, 20)],
  recurring_storage_cost: {rates_as_of: "2026-12-05", scope: "Storage only; illustrative.",
    scenarios: [{provider: "Example", monthly_usd: "0.000001", annual_usd: "0.000012"}]},
};

test("confirmation summarizes distinct reset coverage, gaps, expansion, and scoped costs", () => {
  const lines = context.importConfirmationLines(plan).join("\n");
  assert.match(lines, /Inventory scan: 42/);
  assert.match(lines, /Requested ledgers: 18/);
  assert.match(lines, /Whole compressed batches: 3; listed compressed size: 600 bytes/);
  assert.match(lines, /Whole-batch coverage: 2025-06-18: 2–17/);
  assert.match(lines, /Whole-batch coverage: 2025-12-18: 2–12/);
  assert.match(lines, /Additional ledgers outside requested ranges: 12/);
  assert.match(lines, /Requested ledgers without listed coverage: 3/);
  assert.match(lines, /Uncovered: 2025-06-18: 18–20/);
  assert.match(lines, /Storage only; illustrative/);
  assert.ok(lines.includes("Example: USD 0.000001/month"));
  assert.match(lines, /Warning:/);
  assert.match(lines, /No import has started/);
  assert.equal(plan.objects[0].last_ledger, 12);
});

test("empty coverage is warned about, not treated as a complete import", () => {
  const lines = context.importConfirmationLines({
    scan_id: 42, ranges: [range(a, 2, 3)], objects: [], missing_ranges: [range(a, 2, 3)]
  }).join("\n");
  assert.match(lines, /Whole compressed batches: 0/);
  assert.match(lines, /Requested ledgers without listed coverage: 2/);
  assert.match(lines, /Warning:/);
});

test("confirmation clears on edits and errors and cannot be restored by a stale response", async () => {
  const list = {children: [], ownerDocument: {createElement: () => ({})},
    replaceChildren() { this.children = []; }, append(item) { this.children.push(item); }};
  const pending = [];
  const refresh = context.attachObjectResolution({value: ""}, {textContent: ""},
    () => new Promise(resolve => pending.push(resolve)), null, list);
  const first = refresh(plan.ranges);
  pending[0]({ok: true, json: async () => plan});
  await first;
  assert.ok(list.children.some(item => /Inventory scan: 42/.test(item.textContent)));
  const stale = refresh(plan.ranges);
  assert.equal(list.children.length, 0);
  const current = refresh(plan.ranges.slice(0, 1));
  pending[2]({ok: false, json: async () => ({error: "Unavailable"})});
  await current;
  pending[1]({ok: true, json: async () => plan});
  await stale;
  assert.equal(list.children.length, 0);
  const last = refresh(plan.ranges);
  await refresh([]);
  pending[3]({ok: true, json: async () => plan});
  await last;
  assert.equal(list.children.length, 0);
});
