import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

import {readCoverage, loadCoverage} from "../web/hosted-coverage.mjs";

test("hosted coverage merges imported ranges, reports gaps, and keeps resets separate", () => {
  const snapshot = {schema:"stellar-testnet-archive-coverage-v1", resets:[
    {reset_date:"2026-08-14", ranges:[[10,10],[4,6],[6,7]]},
    {reset_date:"2026-05-01", ranges:[[2,2]]}
  ]};
  const [older, newer] = readCoverage(JSON.stringify(snapshot));
  assert.equal(older.covered_ledger_count, 1);
  assert.deepEqual(older.missing_ranges, []);
  assert.equal(newer.covered_ledger_count, 5);
  assert.deepEqual(newer.covered_ranges, [{first:4,last:7},{first:10,last:10}]);
  assert.deepEqual(newer.missing_ranges, [{first:2,last:3},{first:8,last:9}]);
  assert.equal(newer.assessed_through, 10);
  assert.equal(newer.tail_unknown, true);
});

test("hosted coverage fails closed on invalid snapshots and distinguishes empty from unavailable", async () => {
  const schema = "stellar-testnet-archive-coverage-v1";
  const reset = {reset_date:"2026-08-14", ranges:[[2,4294967295]]};
  assert.equal(readCoverage(JSON.stringify({schema, resets:[reset]}))[0].covered_ledger_count, 4294967294);
  for (const resets of [[reset,reset], [{...reset, ranges:[[1,2]]}],
    [{...reset, ranges:[[2,4294967296]]}], [{...reset, ranges:[]}],
    [{...reset, reset_date:"2026-02-30"}], [{...reset, ranges:[[4,2]]}]]) {
    assert.throws(() => readCoverage(JSON.stringify({schema,resets})));
  }
  assert.throws(() => readCoverage("{}"));
  assert.throws(() => readCoverage('{"schema":"stellar-testnet-archive-coverage-v1","resets":[],"resets":[]}'));
  assert.deepEqual(await loadCoverage(async (path, options) => {
    assert.equal(path, "./archive-coverage.json");
    assert.equal(options.credentials, "omit");
    return {ok:true, text:async () => JSON.stringify({schema,resets:[]})};
  }), []);
  await assert.rejects(loadCoverage(async () => ({ok:false})), /unavailable/);
  await assert.rejects(loadCoverage(async () => ({ok:true, text:async () => "<html>"})));
});

test("hosted coverage is discoverable and uses same-origin snapshot only", () => {
  const index = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  const page = readFileSync(new URL("../web/coverage.html", import.meta.url), "utf8");
  assert.match(index, /href="coverage\.html"/);
  assert.match(page, /connect-src 'self'/);
  assert.match(page, /id="import-coverage-table" class="table-wrap" hidden/);
  assert.match(page, /trailing gaps are unknown/);
});
