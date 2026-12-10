import assert from "node:assert/strict";
import test from "node:test";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {transferSummary} from "../../web/operation/operation-transfers.mjs";

const hash = "ab".repeat(32), account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const native = {kind:"native"}, credit = {kind:"credit",code_hex:"55534400",issuer:account};
const payment = {source:account,destination:account,asset:credit,amount:"9223372036854775807"};
const path = {source:account,destination:account,send_asset:native,dest_asset:credit,
  send_amount:"10000000",dest_amount:"-1",path:[credit,native]};
const index = (types, transfers) => ({schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
  source_uri:"source",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
    transaction_operations:{[hash]:types},
    ...(transfers === undefined ? {} : {transaction_operation_transfers:{[hash]:transfers}})}]});

test("render exact amounts, distinct path limits, and original positions", () => {
  const data = validateIndex(index(["PAYMENT","BUMP_SEQUENCE","PATH_PAYMENT_STRICT_SEND","PATH_PAYMENT_STRICT_RECEIVE"],
    [payment,null,path,path]));
  const first = operationPage([data],null,1), second = operationPage([data],first.nextCursor,3);
  assert.deepEqual(first.rows[0].transfer,payment);
  assert.match(transferSummary("PAYMENT",payment),/922337203685\.4775807 USD:/);
  assert.equal(second.rows[0].transfer,null);
  assert.match(transferSummary(second.rows[1].type,second.rows[1].transfer),/Send exact: 1\.0000000 XLM; Receive minimum: -0\.0000001 USD:/);
  assert.match(transferSummary(second.rows[2].type,second.rows[2].transfer),/Send maximum: 1\.0000000 XLM; Receive exact:/);
  assert.match(transferSummary("PAYMENT",operationPage([validateIndex(index(["PAYMENT"]))]).rows[0].transfer),/Unavailable/);
  assert.equal(transferSummary("BUMP_SEQUENCE",null),"—");
});

test("reject invalid or misassociated transfer rows", () => {
  for (const row of [{...payment,amount:1},{...payment,amount:"9223372036854775808"},
    {...payment,amount:"-0"},{...payment,asset:{kind:"credit",code_hex:"USD",issuer:account}},
    {...payment,destination:"invalid"},{...payment,extra:true}]) {
    assert.throws(() => validateIndex(index(["PAYMENT"],[row])),/Invalid operation transfers/);
  }
  assert.throws(() => validateIndex(index(["BUMP_SEQUENCE"],[payment])),/Invalid operation transfers/);
  assert.throws(() => validateIndex(index(["PAYMENT"],[])),/Invalid operation transfers/);
  assert.throws(() => validateIndex(index(["PATH_PAYMENT_STRICT_SEND"],[{...path,path:Array(6).fill(native)}])),/Invalid operation transfers/);
  const wrong = index(["PAYMENT"],[payment]);
  wrong.ledgers[0].transaction_operation_transfers = {["cd".repeat(32)]:[payment]};
  assert.throws(() => validateIndex(wrong),/Invalid operation transfers/);
});
