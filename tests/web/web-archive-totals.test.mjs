import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {RECORD_TYPES, SUMMARY_SCHEMA, validateSummary, renderSummary} from "../../web/archive/archive-totals.mjs";

const snapshot = (totals) => ({
  schema: SUMMARY_SCHEMA, as_of: "2026-08-14T00:00:00Z", totals
});
const valid = snapshot({ledgers:1234, transactions:5678, operations:9012, contract_events:0});
const unpublished = {schema:SUMMARY_SCHEMA, as_of:null, totals:null};
const response = data => async () => ({ok:true, json:async () => data});

function fixture() {
  const fields = Object.fromEntries(RECORD_TYPES.map(key => [key, {textContent:"Unavailable"}]));
  const status = {textContent:"Loading imported record totals…"};
  const root = {querySelector: selector => selector === "#archive-totals-status" ?
    status : fields[selector.match(/"([^"]+)"/)[1]]};
  return {root, fields, status};
}

test("renders all four hosted counts, including a genuine zero", async () => {
  const {root, fields, status} = fixture();
  await renderSummary(root, async (url, options) => {
    assert.equal(url.pathname.split("/").at(-1), "archive-summary.json");
    assert.equal(options.credentials, "omit");
    assert.equal(options.redirect, "error");
    return {ok:true, json:async () => valid};
  });
  assert.deepEqual(Object.values(fields).map(field => field.textContent),
    ["1,234", "5,678", "9,012", "0"]);
  assert.match(status.textContent, /2026-08-14T00:00:00.000Z/);
});

test("unpublished, failed, and malformed summaries never invent counts", async () => {
  for (const fetchSummary of [
    response(unpublished), response(snapshot({ledgers:1})),
    async () => ({ok:false}), async () => { throw new Error("offline"); }
  ]) {
    const {root, fields, status} = fixture();
    await renderSummary(root, fetchSummary);
    assert.deepEqual(Object.values(fields).map(field => field.textContent), Array(4).fill("Unavailable"));
    assert.match(status.textContent, /unavailable|not been published/);
  }
});

test("only complete nonnegative safe integer counts are accepted", () => {
  assert.deepEqual(validateSummary(valid), valid);
  assert.deepEqual(validateSummary(unpublished), unpublished);
  for (const value of [-1, 1.5, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1, "2", null]) {
    assert.throws(() => validateSummary(snapshot({...valid.totals, operations:value})));
  }
  assert.throws(() => validateSummary({...valid, as_of:"invalid"}));
  assert.throws(() => validateSummary({...valid, schema:"other"}));
});

test("homepage wires each metric and the published snapshot validates", () => {
  const html = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  assert.match(html, /src="archive\/archive-totals\.mjs"/);
  assert.match(html, /connect-src 'self'/);
  for (const key of RECORD_TYPES) assert.ok(html.includes('data-archive-total="' + key + '"'));
  const published = JSON.parse(readFileSync(new URL("../../web/archive-summary.json", import.meta.url), "utf8"));
  assert.doesNotThrow(() => validateSummary(published));
});
