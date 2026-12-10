import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionOperationDetails} from "../../web/transaction/transaction-operations.mjs";

const reset = "2025-06-18", hash = "ab".repeat(32), sibling = "cd".repeat(32);
const index = (source, operations, date = reset, hashes = [sibling, hash.toUpperCase()]) => ({
  schema:"stellar-testnet-search-v1", reset_date:date, artifact_sha256:hash, source_uri:source,
  ledgers:[{sequence:2, transaction_hashes:hashes,
    ...(operations === undefined ? {} : {transaction_operations:operations})}]
});

test("operation positions preserve duplicates, original order, and reset-specific observations", () => {
  const vector = ["PAYMENT", "CREATE_ACCOUNT", "PAYMENT"];
  const indexes = [
    index("current", {[hash]:vector}), index("empty", {[hash]:[]}), index("legacy"),
    index("other-reset", {[hash]:["INFLATION"]}, "2025-08-14"),
    index("ambiguous", undefined, reset, [hash, hash.toUpperCase()])
  ].map(validateIndex);
  const observations = relatedRecord(indexes, reset, 2, hash).observations;
  assert.deepEqual(observations.map(o => o.transactionOperations), [vector, [], null, null]);
  assert.deepEqual(transactionOperationDetails(vector), [
    ["Submitted operations (original order)", 3],
    ["Operation 0 (zero-based)", "PAYMENT"], ["Operation 1 (zero-based)", "CREATE_ACCOUNT"],
    ["Operation 2 (zero-based)", "PAYMENT"]
  ]);
  assert.equal(transactionOperationDetails([])[0][1], "None");
  assert.match(transactionOperationDetails(null)[0][1], /Unavailable/);
  assert.ok(relatedRecord(indexes, reset, 2, sibling).observations.every(o => o.transactionOperations === null));
});

test("optional operation vectors reject malformed and unassociated metadata", () => {
  for (const details of [null, [], {[hash]:null}, {[hash]:["<script>"]},
    {[hash]:[1]}, {[hash]:Array(101).fill("PAYMENT")}, {["ef".repeat(32)]:[]},
    {[hash.toUpperCase()]:[]}]) {
    assert.throws(() => validateIndex(index("bad", details)), /Invalid transaction operations/);
  }
  assert.throws(() => validateIndex(index("ambiguous", {[hash]:[]}, reset, [hash, hash])),
    /Invalid transaction operations/);
  validateIndex(index("limit", {[hash]:Array(100).fill("PAYMENT")}));
});
