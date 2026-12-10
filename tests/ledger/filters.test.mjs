import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {filterLedgers, formatCloseTime, validateIndex} from "../../web/search/search.mjs";

const reset = "2025-06-18", other = "2025-08-14";
const seconds = value => String(Date.parse(value + "Z") / 1000);
const at = "2025-06-18T12:00:00";
const batch = (date, ledgers) => validateIndex({
  schema: "stellar-testnet-search-v1", reset_date: date,
  source_uri: date, artifact_sha256: "ab".repeat(32),
  ledgers: ledgers.map(ledger => ({transaction_hashes: [], ...ledger}))
});
const indexes = [
  batch(reset, [{sequence: 2, close_time: seconds(at), protocol_version: 22},
    {sequence: 3, close_time: seconds("2025-06-18T12:00:01"), protocol_version: 23},
    {sequence: 4}]),
  batch(other, [{sequence: 2, close_time: seconds(at), protocol_version: 22}])
];
const ids = result => result.matches.map(row => [row.reset, row.sequence]);

test("all ledger filters combine, use inclusive UTC bounds, and preserve reset identity", () => {
  assert.deepEqual(ids(filterLedgers(indexes, {sequence: "2"})), [[reset, 2], [other, 2]]);
  assert.deepEqual(ids(filterLedgers(indexes, {reset, sequence: "2", from: at, to: at, protocol: "22"})), [[reset, 2]]);
  assert.deepEqual(ids(filterLedgers(indexes, {reset, from: "2025-06-18T12:00:01", protocol: "23"})), [[reset, 3]]);
  assert.equal(filterLedgers(indexes, {reset, protocol: "22"}).missing, 1);
  assert.equal(filterLedgers(indexes, {reset, to: at}).missing, 1);
  assert.equal(filterLedgers(indexes, {reset}).matches[2].closeTime, "Unknown");
  assert.equal(filterLedgers(indexes, {reset}).matches[2].protocol, "Unknown");
  assert.equal(filterLedgers(indexes, {reset, sequence: "2"}).matches[0].closeTime, at + ".000Z");
  assert.deepEqual(ids(filterLedgers(indexes, {reset: "2025-12-18"})), []);
});

test("invalid filter values and malformed optional index metadata fail closed", () => {
  for (const filters of [{sequence: "1"}, {sequence: "4294967296"}, {protocol: "-1"},
    {protocol: "1.5"}, {reset: "2025-02-30"}, {from: "2025-02-30T00:00"},
    {from: "2025-06-18T24:00"}, {from: at, to: "2025-06-18T11:59:59"}]) {
    assert.throws(() => filterLedgers(indexes, filters));
  }
  assert.equal(batch(reset, [{sequence: 2, close_time: 123}]).ledgers[0].close_time, 123);
  for (const fields of [{close_time: Number.MAX_SAFE_INTEGER + 1}, {close_time: "01"},
    {close_time: "18446744073709551616"}, {protocol_version: "23"}, {protocol_version: -1}]) {
    assert.throws(() => batch(reset, [{sequence: 2, ...fields}]));
  }
  assert.equal(formatCloseTime("18446744073709551615"), "18446744073709551615 Unix seconds");
});

test("ledger results are bounded and the explorer exposes labeled filters", () => {
  const large = batch(reset, Array.from({length: 501}, (_, i) => ({sequence: i + 2})));
  const result = filterLedgers([large]);
  assert.equal(result.total, 501);
  assert.equal(result.matches.length, 500);
  const html = readFileSync(new URL("../../web/ledgers.html", import.meta.url), "utf8");
  for (const field of ["search-reset", "query", "ledger-from", "ledger-to", "ledger-protocol"]) {
    assert.ok(html.includes('<label for="' + field + '">'));
    assert.ok(html.includes('<input id="' + field + '"'));
  }
  assert.match(html, /connect-src 'none'/);
});
