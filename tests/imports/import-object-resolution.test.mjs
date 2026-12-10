import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

const script = readFileSync(new URL("../../tools/imports/import-range-selection.js", import.meta.url), "utf8");
const context = {document: {getElementById: () => null}, URLSearchParams};
runInNewContext(script, context);

test("automatic resolution clears stale plans and ignores out-of-order responses", async () => {
  const output = {value: ""}, status = {textContent: ""}, pending = [];
  const refresh = context.attachObjectResolution(output, status, (url, options) =>
    new Promise(resolve => pending.push({url, options, resolve})));
  const range = {reset_date: "2025-06-18", first_ledger: 2, last_ledger: 10};
  const old = refresh([range]);
  const current = refresh([{...range, last_ledger: 20}]);
  assert.equal(output.value, "");
  assert.equal(JSON.parse(new URL(pending[1].url, "https://example.test").searchParams.get("ranges"))[0].last_ledger, 20);
  assert.equal(pending[1].options.credentials, "same-origin");
  const plan = {objects: [{object_key: "new"}], missing_ranges: []};
  pending[1].resolve({ok: true, json: async () => plan});
  await current;
  assert.deepEqual(JSON.parse(output.value), plan);
  pending[0].resolve({ok: true, json: async () => ({objects: [], missing_ranges: []})});
  await old;
  assert.deepEqual(JSON.parse(output.value), plan);
  await refresh([]);
  assert.equal(output.value, "");
  const failed = refresh([range]);
  pending[2].resolve({ok: false, json: async () => ({error: "Unavailable"})});
  await failed;
  assert.equal(output.value, "");
  assert.match(status.textContent, /Unavailable/);
});


test("estimate summary labels observations, costs, assumptions, and unknowns", async () => {
  const output = {value: ""}, status = {textContent: ""}, estimates = {textContent: ""};
  const pending = [];
  const refresh = context.attachObjectResolution(output, status, () =>
    new Promise(resolve => pending.push(resolve)), estimates);
  const range = {reset_date: "2025-06-18", first_ledger: 2, last_ledger: 10};
  const plan = {objects: [{object_key: "batch"}], missing_ranges: [range],
    recurring_storage_cost: {compressed_bytes: 100, object_count: 1, rates_as_of: "2026-12-05",
      scope: "One full copy; constant capacity; excludes requests and transfer.",
      scenarios: [{provider: "Example", monthly_usd: "0.000000", annual_usd: "0.000001",
        billing_unit_bytes: 1000000000, usd_per_unit_month: "0.015"}]}};
  const old = refresh([range]);
  const current = refresh([range]);
  assert.match(estimates.textContent, /pending/);
  pending[1]({ok: true, json: async () => plan});
  await current;
  const summary = estimates.textContent;
  for (const phrase of ["observations, not verified imports", "Uncovered intervals are excluded",
    "Listed compressed bytes: 100", "estimated USD 0.000000/month", "USD 0.000001/year",
    "2026-12-05", "1000000000 bytes/month", "constant capacity", "excludes requests",
    "zero may reflect rounding", "require separate verified samples"]) {
    assert.ok(summary.includes(phrase), phrase);
  }
  pending[0]({ok: true, json: async () => ({objects: [], missing_ranges: []})});
  await old;
  assert.equal(estimates.textContent, summary);
  await refresh([]);
  assert.equal(estimates.textContent, "No current estimate.");
  const failed = refresh([range]);
  pending[2]({ok: false, json: async () => ({error: "Unavailable"})});
  await failed;
  assert.match(estimates.textContent, /Estimates unavailable/);
  assert.equal(output.value, "");
  const absent = refresh([range]);
  pending[3]({ok: true, json: async () => ({objects: [], missing_ranges: []})});
  await absent;
  assert.match(estimates.textContent, /cost estimate unavailable/);
});
