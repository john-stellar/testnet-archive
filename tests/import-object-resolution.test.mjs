import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

const script = readFileSync(new URL("../tools/import-range-selection.js", import.meta.url), "utf8");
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
