import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex, searchIndexes} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionEnvelopeDetails} from "../../web/transaction/transaction-envelopes.mjs";

const hash = "ab".repeat(32), inner = "12".repeat(32);
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const reset = "2025-06-18";
const bump = {type:"fee-bump", fee_source:source, inner_hash:inner, inner_source:source,
  inner_sequence:"9223372036854775807", inner_fee_bid_stroops:"4294967295", inner_operation_count:0};

function index(name, fields = {}, date = reset) {
  return {schema:"stellar-testnet-search-v1", reset_date:date, source_uri:name,
    artifact_sha256:"cd".repeat(32), ledgers:[{sequence:2, transaction_hashes:[hash], ...fields}]};
}

test("retain envelope type and exact inner identity per observation, not as a second result", () => {
  const indexes = [
    index("bump", {transaction_envelopes:{[hash]:bump}}),
    index("ordinary", {transaction_envelopes:{[hash]:{type:"v1"}}}),
    index("legacy"),
    index("other reset", {transaction_envelopes:{[hash]:{type:"v0"}}}, "2025-08-14")
  ].map(validateIndex);
  const rows = relatedRecord(indexes, reset, 2, hash).observations;
  assert.deepEqual(rows.map(o => o.source), ["bump","ordinary","legacy"]);
  assert.deepEqual(rows.map(o => o.transactionEnvelope), [bump,{type:"v1"},null]);
  assert.ok(transactionEnvelopeDetails(rows[0].transactionEnvelope).some(([label,value]) =>
    label === "Inner transaction sequence" && value === bump.inner_sequence));
  assert.deepEqual(transactionEnvelopeDetails(rows[1].transactionEnvelope), [["Envelope type","Transaction (v1)"]]);
  assert.match(transactionEnvelopeDetails(null)[0][1], /Unavailable/);
  assert.deepEqual(searchIndexes(indexes, inner), []);
});

test("reject malformed details and ambiguous processing identities", () => {
  for (const row of [null, [], {}, {type:"v0", inner_hash:inner}, {...bump, type:"unknown"},
    {...bump, fee_source:"G" + "A".repeat(55)}, {...bump, inner_hash:"wrong"},
    {...bump, inner_sequence:"9223372036854775808"}, {...bump, inner_sequence:1},
    {...bump, inner_fee_bid_stroops:"4294967296"}, {...bump, inner_fee_bid_stroops:"-1"},
    {...bump, inner_operation_count:101}, {...bump, inner_operation_count:0.5}]) {
    assert.throws(() => validateIndex(index("bad", {transaction_envelopes:{[hash]:row}})), /Invalid transaction envelope/);
  }
  assert.throws(() => validateIndex(index("unknown", {transaction_envelopes:{[inner]:bump}})), /Invalid transaction envelope/);
  assert.throws(() => validateIndex(index("duplicate", {
    transaction_hashes:[hash,hash.toUpperCase()], transaction_envelopes:{[hash]:bump}
  })), /Invalid transaction envelope/);
});
