import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionResultDetails} from "../../web/transaction/transaction-results.mjs";

const reset = "2025-06-18", hash = "ab".repeat(32), sibling = "cd".repeat(32);
const result = (code, name, inner) => ({code, name, ...(inner ? {inner} : {})});
const index = (source, results, date = reset) => ({
  schema:"stellar-testnet-search-v1", reset_date:date, artifact_sha256:hash, source_uri:source,
  ledgers:[{sequence:2, transaction_hashes:[hash.toUpperCase(), sibling],
    ...(results === undefined ? {} : {transaction_results:results})}]
});
const rows = value => Object.fromEntries(transactionResultDetails(value));

test("ordinary and fee-bump outcomes preserve exact codes and explicit unknowns", () => {
  for (const [value, status] of [
    [result(0, "txSUCCESS"), "Success"], [result(-5, "txBAD_SEQ"), "Failure"],
    [result(1, "txFEE_BUMP_INNER_SUCCESS", result(0, "txSUCCESS")), "Success"],
    [result(-13, "txFEE_BUMP_INNER_FAILED", result(-1, "txFAILED")), "Failure"],
    [result(2, "txFUTURE"), "Unknown result code"]
  ]) {
    validateIndex(index("test", {[hash]:value}));
    const detail = rows(value);
    assert.equal(detail["Transaction status"], status);
    assert.equal(detail["Transaction result code"], value.name + " (" + value.code + ")");
    if (value.inner) assert.equal(detail["Fee-bump inner result code"], value.inner.name + " (" + value.inner.code + ")");
  }
});

test("result observations stay source- and reset-qualified and retain legacy unknowns", () => {
  const indexes = [
    index("success", {[hash]:result(0, "txSUCCESS")}),
    index("failure", {[hash]:result(-5, "txBAD_SEQ")}),
    index("legacy"), index("other", {[hash]:result(0, "txSUCCESS")}, "2025-08-14")
  ].map(validateIndex);
  const observations = relatedRecord(indexes, reset, 2, hash).observations;
  assert.deepEqual(observations.map(o => rows(o.transactionResult)["Transaction status"]),
    ["Success", "Failure", "Unavailable in this index — regenerate from XDR"]);
  assert.ok(relatedRecord(indexes, reset, 2, sibling).observations.every(o => o.transactionResult === null));
});

test("reject unrelated hashes, malformed values, inconsistent codes, and missing inner results", () => {
  for (const value of [null, [], {["ef".repeat(32)]:result(0, "txSUCCESS")},
    {[hash]:null}, {[hash]:result("0", "txSUCCESS")}, {[hash]:result(0, "txFAILED")},
    {[hash]:result(-5, "txSUCCESS")}, {[hash]:result(2147483648, "txFUTURE")},
    {[hash]:result(-5, "<script>")}, {[hash]:result(1, "txFEE_BUMP_INNER_SUCCESS")},
    {[hash]:result(0, "txSUCCESS", result(0, "txSUCCESS"))},
    {[hash]:result(-13, "txFEE_BUMP_INNER_FAILED", result(1, "txFEE_BUMP_INNER_SUCCESS"))}]) {
    assert.throws(() => validateIndex(index("bad", value)), /Invalid transaction result/);
  }
});
