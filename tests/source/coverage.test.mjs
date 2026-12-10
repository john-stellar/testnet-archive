import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {readSourceCoverage, compareCoverage, showSourceCoverage, subtractRanges} from "../../web/source-coverage.mjs";
import {readCoverage} from "../../web/hosted-coverage.mjs";

const source = {schema:"stellar-testnet-source-coverage-v1", observed_at_utc:"2026-09-01T00:00:00+00:00",
  resets:[{reset_date:"2026-08-14", ranges:[[4,8],[7,10],[12,15]]},
    {reset_date:"2026-05-01", ranges:[]}]};
const imported = {schema:"stellar-testnet-archive-coverage-v1", resets:[
  {reset_date:"2026-08-14", ranges:[[2,5],[8,13]]},
  {reset_date:"2026-02-01", ranges:[[2,3]]}]};
const readySource = {state:"ready", value:readSourceCoverage(JSON.stringify(source))};
const readyImported = {state:"ready", value:readCoverage(JSON.stringify(imported))};

test("comparison separates source gaps, imports, unimported ranges, and unknown bounds", () => {
  const [archiveOnly, empty, both] = compareCoverage(readySource, readyImported);
  assert.equal(archiveOnly.available, null);
  assert.equal(archiveOnly.source_gaps, null);
  assert.deepEqual(archiveOnly.imported, [{first:2,last:3}]);
  assert.deepEqual(empty.available, []);
  assert.equal(empty.source_through, null);
  assert.equal(empty.source_gaps, null);
  assert.deepEqual(both.available, [{first:4,last:10},{first:12,last:15}]);
  assert.deepEqual(both.source_gaps, [{first:2,last:3},{first:11,last:11}]);
  assert.deepEqual(both.unimported, [{first:6,last:7},{first:14,last:15}]);
  assert.equal(both.source_through, 15);
  assert.deepEqual(subtractRanges([{first:2,last:4294967295}], [{first:3,last:4294967294}]),
    [{first:2,last:2},{first:4294967295,last:4294967295}]);
});

test("unavailable snapshots do not imply missing data; explicit empty archive does", () => {
  const rows = compareCoverage(readySource, {state:"unavailable"});
  assert.equal(rows[1].imported, null);
  assert.equal(rows[1].unimported, null);
  assert.deepEqual(compareCoverage(readySource, {state:"empty",value:[]})[1].unimported, rows[1].available);
  assert.equal(compareCoverage({state:"error"}, readyImported)[0].source_gaps, null);
  assert.deepEqual(compareCoverage({state:"error"}, {state:"unavailable"}), []);
});

test("source snapshot validates dates, bounds and identities, and fetches same-origin only", async () => {
  for (const invalid of [{...source,observed_at_utc:"2026-02-30T00:00:00Z"},
    {...source,resets:[source.resets[0],source.resets[0]]},
    {...source,resets:[{reset_date:"2026-08-14",ranges:[[1,4]]}]},
    {...source,resets:[{reset_date:"2026-08-14",ranges:[[2,4294967296]]}]}]) {
    assert.throws(() => readSourceCoverage(JSON.stringify(invalid)));
  }
  const render = () => {};
  assert.equal((await showSourceCoverage(render, async (url, opts) => {
    assert.ok(url.pathname.endsWith("/source-coverage.json"));
    assert.equal(opts.credentials, "omit");
    return {ok:true,text:async () => JSON.stringify(source)};
  })).state,"ready");
  assert.equal((await showSourceCoverage(render, async () => ({ok:false,status:404}))).state,"unavailable");
  assert.equal((await showSourceCoverage(render, async () => ({ok:true,text:async () => "{}"}))).state,"error");
  assert.equal((await showSourceCoverage(render, async () => ({ok:true,text:async () => JSON.stringify({...source,resets:[]})}))).state,"empty");
  const page = readFileSync(new URL("../../web/coverage.html", import.meta.url), "utf8");
  assert.match(page,/id="comparison-table" class="table-wrap" hidden/);
  assert.match(page,/Available but not imported/);
  assert.match(page,/Missing upstream within listed bounds/);
});
