import assert from "node:assert/strict";
import test from "node:test";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionRecordExport} from "../../web/transaction/transaction-download.mjs";

const reset = "2025-06-18", hash = "ab".repeat(32), sibling = "cd".repeat(32);
const index = (source, hashes, details = {}, date = reset, sequence = 2) => validateIndex({
  schema:"stellar-testnet-search-v1", reset_date:date, artifact_sha256:sibling, source_uri:source,
  ledgers:[{sequence, transaction_hashes:hashes, ...details}]
});

test("transaction JSON preserves precise values, vectors, source observations, and reset identity", () => {
  const metadata = {
    transaction_fees: [{fee_bid_stroops:null, fee_charged_stroops:"0"},
      {fee_bid_stroops:"9223372036854775807", fee_charged_stroops:"9007199254740993"}],
    transaction_envelopes: {[hash]:{type:"v1"}},
    transaction_results: {[hash]:{code:-5,name:"txBAD_SEQ"}},
    transaction_memo_preconditions: {[hash]:{memo_xdr:"00000000",preconditions_xdr:"00000000"}},
    transaction_operations: {[hash]:["PAYMENT","CREATE_ACCOUNT","PAYMENT"]},
    transaction_signatures: {[hash]:{envelope:[]}},
    transaction_state_changes: {[hash]:{count:0,rows:[]}}
  };
  const selected = [
    index("s3://example/current", [sibling, hash.toUpperCase()], metadata),
    index("s3://example/legacy", [hash]),
    index("s3://example/ambiguous", [hash, sibling, hash.toUpperCase()]),
    index("s3://example/elsewhere", [hash], {}, "2025-08-14"),
    index("s3://example/later", [hash], {}, reset, 3)
  ];
  const data = JSON.parse(JSON.stringify(transactionRecordExport(relatedRecord(selected, reset, 2, hash))));
  assert.equal(data.schema, "stellar-testnet-transaction-record-v1");
  assert.equal(data.network, "Testnet");
  assert.equal(data.reset_date, reset);
  assert.equal(data.ledger_sequence, 2);
  assert.equal(data.transaction_hash, hash);
  assert.equal(data.verification, "not_checked");
  assert.match(data.scope, /not independently verified/);
  assert.deepEqual(data.observations.map(row => row.source_uri), [
    "s3://example/current", "s3://example/legacy", "s3://example/ambiguous"
  ]);
  assert.deepEqual(data.observations[0], {
    source_uri:"s3://example/current", artifact_sha256:sibling,
    transaction_positions:[1], ledger_transaction_count:2,
    envelope:metadata.transaction_envelopes[hash],
    ...metadata.transaction_fees[1],
    result:metadata.transaction_results[hash],
    memo_preconditions:metadata.transaction_memo_preconditions[hash],
    operations:metadata.transaction_operations[hash],
    state_changes:metadata.transaction_state_changes[hash],
    signatures:metadata.transaction_signatures[hash]
  });
  for (const row of data.observations.slice(1)) {
    for (const field of ["envelope","fee_bid_stroops","fee_charged_stroops","result",
      "memo_preconditions","operations","state_changes","signatures"]) assert.equal(row[field], null);
  }
  assert.deepEqual(data.observations[1].transaction_positions, [0]);
  assert.deepEqual(data.observations[2].transaction_positions, [0,2]);
});

test("ledger-only and missing records cannot be exported as transactions", () => {
  const selected = [index("source", [hash])];
  assert.throws(() => transactionRecordExport(relatedRecord(selected, reset, 2)), /matching transaction/);
  assert.throws(() => transactionRecordExport(relatedRecord(selected, reset, 2, sibling)), /matching transaction/);
});
