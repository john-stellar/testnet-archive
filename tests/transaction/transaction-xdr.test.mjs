import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionXdrDetails} from "../../web/transaction/transaction-xdr.mjs";

const reset = "2025-06-18", hash = "ab".repeat(32), sibling = "cd".repeat(32);
const xdr = {envelope_xdr:"AQIDBA==", result_xdr:"AQIDBAUGBwg=", metadata_xdr:"AQIDBAUGBwgJCgsM"};
const index = (source, map, date = reset, hashes = [sibling, hash.toUpperCase()]) => ({
  schema:"stellar-testnet-search-v1", reset_date:date, artifact_sha256:hash, source_uri:source,
  ledgers:[{sequence:2, transaction_hashes:hashes, ...(map === undefined ? {} : {transaction_xdr:map})}]
});

test("exact Base64 values remain scoped to each reset and source observation", () => {
  const partial = {...xdr, envelope_xdr:null};
  const indexes = [
    index("current", {[hash]:xdr}), index("partial", {[hash]:partial}), index("legacy"),
    index("other-reset", {[hash]:xdr}, "2025-08-14"),
    index("ambiguous", undefined, reset, [hash, hash])
  ].map(validateIndex);
  const observations = relatedRecord(indexes, reset, 2, hash).observations;
  assert.deepEqual(observations.map(o => o.transactionXdr), [xdr, partial, null, null]);
  assert.deepEqual(transactionXdrDetails(xdr), [
    ["Transaction envelope XDR (Base64)", xdr.envelope_xdr],
    ["Transaction result XDR (Base64)", xdr.result_xdr],
    ["Transaction metadata XDR (Base64)", xdr.metadata_xdr]
  ]);
  assert.match(transactionXdrDetails(partial)[0][1], /Unavailable/);
  assert.ok(transactionXdrDetails(null).every(([, value]) => /Unavailable/.test(value)));
  assert.ok(relatedRecord(indexes, reset, 2, sibling).observations.every(o => o.transactionXdr === null));
});

test("reject malformed, noncanonical, unaligned, and unassociated XDR fields", () => {
  for (const value of ["", "AQID", "AQIDBB==", "AQIDBA=\n", "AQIDBA==\n", "<script>", 42, null]) {
    assert.throws(() => validateIndex(index("bad", {[hash]:{...xdr, result_xdr:value}})), /Invalid transaction XDR/);
  }
  for (const map of [null, [], {[hash]:null}, {[hash]:{...xdr, extra:1}},
    {[hash]:{envelope_xdr:null, result_xdr:xdr.result_xdr}},
    {[sibling.toUpperCase()]:xdr}, {["ef".repeat(32)]:xdr}]) {
    assert.throws(() => validateIndex(index("bad", map)), /Invalid transaction XDR/);
  }
  assert.throws(() => validateIndex(index("ambiguous", {[hash]:xdr}, reset, [hash, hash])),
    /Invalid transaction XDR/);
});
