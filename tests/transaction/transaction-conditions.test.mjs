import test from "node:test";
import assert from "node:assert/strict";
import {transactionConditionDetails} from "../../web/transaction/transaction-conditions.mjs";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";

const u32 = n => n.toString(16).padStart(8, "0");
const u64 = n => BigInt.asUintN(64, BigInt(n)).toString(16).padStart(16, "0");
const hash = "ab".repeat(32), sibling = "cd".repeat(32);
const none = u32(0);
const details = (memo_xdr, preconditions_xdr = none) => ({memo_xdr, preconditions_xdr});
const rows = (memo, cond) => Object.fromEntries(transactionConditionDetails(details(memo, cond)));

test("memo discriminants preserve exact uint64 and binary text", () => {
  assert.equal(rows(none).Memo, "None");
  assert.equal(rows(u32(1) + u32(0)).Memo, 'Text: "" (hex: empty)');
  assert.equal(rows(u32(1) + u32(3) + "61ff6200").Memo, "Text (non-UTF-8 bytes): 61ff62");
  assert.equal(rows(u32(1) + u32(3) + "3c613e00").Memo, 'Text: "<a>" (hex: 3c613e)');
  assert.equal(rows(u32(2) + u64(2n**64n-1n)).Memo, "ID: 18446744073709551615");
  assert.equal(rows(u32(3) + hash).Memo, "Hash: " + hash);
  assert.equal(rows(u32(4) + hash).Memo, "Return hash: " + hash);
});

test("precondition variants preserve bounds, sequence values and all signer arms", () => {
  assert.equal(rows(none).Preconditions, "None");
  assert.equal(rows(none, u32(1) + u64(5) + u64(0))["Time bounds (Unix seconds)"], "5 to unbounded (0)");
  const v2 = u32(2) + u32(1) + u64(1) + u64(2n**64n-1n) +
    u32(1) + u32(2) + u32(5) + u32(1) + u64(-1) + u64(2n**64n-1n) + u32(7) + u32(2);
  for (const [first, second] of [[0, 1], [2, 3]]) {
    const signer = type => u32(type) + hash + (type === 3 ? u32(3) + "abcd1200" : "");
    const r = rows(none, v2 + signer(first) + signer(second));
    assert.equal(r.Preconditions, "V2");
    assert.equal(r["Time bounds (Unix seconds)"], "1 to 18446744073709551615");
    assert.equal(r["Ledger bounds"], "2 to 5 (exclusive)");
    assert.equal(r["Minimum sequence number"], "-1");
    assert.equal(r["Minimum sequence age (seconds)"], "18446744073709551615");
    assert.equal(r["Minimum sequence ledger gap"], "7");
    assert.match(r["Extra signer 1"], new RegExp(hash));
    assert.match(r["Extra signer 2"], new RegExp(hash));
    if (second === 3) assert.match(r["Extra signer 2"], /abcd12$/);
  }
  const empty = rows(none, u32(2) + none.repeat(3) + u64(0) + none.repeat(2));
  assert.equal(empty["Minimum sequence number"], "None");
  assert.equal(empty["Extra signers"], "None");
});

function index(date, source, fields = {}) {
  return {schema:"stellar-testnet-search-v1", reset_date:date, source_uri:source,
    artifact_sha256:hash, ledgers:[{sequence:2, transaction_hashes:[hash, sibling], ...fields}]};
}

test("details remain tied to exact transaction and reset, legacy remains unavailable", () => {
  const date = "2025-06-18";
  const current = index(date, "current", {transaction_memo_preconditions:{[hash]:details(none)}});
  const legacy = index(date, "legacy");
  const other = index("2025-12-18", "other", {transaction_memo_preconditions:{[hash]:details(u32(2) + u64(9))}});
  const indexes = [current, legacy, other].map(validateIndex);
  const observations = relatedRecord(indexes, date, 2, hash).observations;
  assert.equal(observations.length, 2);
  assert.equal(transactionConditionDetails(observations[0].transactionConditions)[0][1], "None");
  assert.match(transactionConditionDetails(observations[1].transactionConditions)[0][1], /Unavailable/);
  assert.ok(relatedRecord(indexes, date, 2, sibling).observations.every(o => o.transactionConditions === null));
});

test("reject malformed, oversized, trailing, unrelated and null detail data", () => {
  const date = "2025-06-18";
  for (const value of [null, [], {[sibling.toUpperCase()]:details(none)},
    {[hash]:null}, {[hash]:details(u32(9))}, {[hash]:details(none + none)},
    {[hash]:details(u32(1) + u32(29) + "00".repeat(32))},
    {[hash]:details(u32(1) + u32(1) + "61010000")},
    {[hash]:details(none, u32(2) + u32(2))},
    {[hash]:details(none, u32(1) + u64(0))}]) {
    assert.throws(() => validateIndex(index(date, "bad", {transaction_memo_preconditions:value})),
      /Invalid transaction memo or preconditions/);
  }
});
