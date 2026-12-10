import assert from "node:assert/strict";
import test from "node:test";
import {operationDetailHref, parseOperationDetail, operationObservations} from "../../web/operation/operation-reference.mjs";

const reset = "2025-06-18", other = "2025-08-14", hash = "ab".repeat(32), sibling = "cd".repeat(32);
const reference = {reset, sequence:2, hash, position:1, operation:1};
const href = operationDetailHref(reset, 2, hash.toUpperCase(), 1, 1);
const fragment = href.slice(href.indexOf("#"));

test("operation routes preserve reset and occurrence identity and reject ambiguous encodings", () => {
  assert.equal(href, "operation.html#reset=" + reset + "&ledger=2&hash=" + hash + "&position=1&operation=1");
  assert.deepEqual(parseOperationDetail(fragment), reference);
  assert.equal(parseOperationDetail(fragment.replace(reset, other)).reset, other);
  assert.equal(parseOperationDetail(operationDetailHref(reset, 4294967295, hash, 4294967295, 99).split("html")[1]).operation, 99);
  for (const bad of [fragment + "\n", fragment + "&operation=1", fragment.replace("position=1", "position=01"),
    fragment.replace("operation=1", "operation=100"), fragment.replace("position=1", "position=4294967296"),
    fragment.replace(reset, "2025-02-30"), fragment.replace("&position=1", ""), fragment.replace("operation=1", "operation=-1")]) {
    assert.throws(() => parseOperationDetail(bad));
  }
  for (const value of [-1, 100, "0", 0.5, null]) assert.throws(() => operationDetailHref(reset, 2, hash, 0, value));
});

test("operation lookup checks exact position, preserves conflicting sources and distinguishes unavailable metadata", () => {
  const batch = (source, date, hashes, vector, sequence = 2) => ({
    reset_date:date, source_uri:source, artifact_sha256:sibling, ledgers:[{
      sequence, transaction_hashes:hashes, ...(vector === null ? {} : {transaction_operations:{[hash]:vector}})
    }]
  });
  const records = operationObservations([
    batch("first", reset, [sibling, hash], ["PAYMENT", "PAYMENT"]),
    batch("overlap", reset, [sibling, hash.toUpperCase()], ["PAYMENT", "SET_OPTIONS"]),
    batch("legacy", reset, [sibling, hash], null),
    batch("short", reset, [sibling, hash], ["PAYMENT"]),
    batch("wrong position", reset, [hash, sibling], ["PAYMENT", "PAYMENT"]),
    batch("duplicate", reset, [hash, hash], null),
    batch("other reset", other, [sibling, hash], ["PAYMENT", "CREATE_ACCOUNT"]),
    batch("other ledger", reset, [sibling, hash], ["PAYMENT", "CREATE_ACCOUNT"], 3)
  ], reference);
  assert.deepEqual(records.map(({source,type}) => [source,type]), [
    ["first","PAYMENT"], ["overlap","SET_OPTIONS"], ["legacy",null], ["short",null],
    ["wrong position",null], ["duplicate",null]
  ]);
  assert.deepEqual(records.slice(2).map(row => row.state), [
    "Operation metadata unavailable in this index", "Operation position not present in this index",
    "Transaction position or hash does not match this index", "Ambiguous transaction hash in this index"
  ]);
  assert.deepEqual(operationObservations([], reference), []);
});
