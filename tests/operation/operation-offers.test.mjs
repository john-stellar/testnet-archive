import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {offerSummary} from "../../web/operation/operation-offers.mjs";

const hash = "ab".repeat(32), seller = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const amount = "9007199254740993";
const intent = {offer_id:"0", selling:"XLM", buying:"USD:" + seller, amount_units:amount, price:[2,3]};
const claim = {kind:1,seller,offer_id:amount,sold:"XLM",sold_units:amount,bought:intent.buying,bought_units:"7"};
const remaining = {...intent,offer_id:amount,amount_units:"42"};
const result = {code:"MANAGE_SELL_OFFER_SUCCESS",effect:0,committed:true,remaining,claims:[claim]};
const detail = {...intent,result};
const types = ["PAYMENT","MANAGE_SELL_OFFER","MANAGE_BUY_OFFER","CREATE_PASSIVE_SELL_OFFER"];
const vector = [null,detail,{...intent,offer_id:amount,amount_units:"0",
  result:{...result,effect:2,remaining:null,claims:[]}},
  {...intent,result:{...result,committed:false}}];
function index(source, data) {
  return {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",artifact_sha256:hash,
    source_uri:source,ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:types},
      ...(data === undefined ? {} : {transaction_operation_offers:{[hash]:data}})}]};
}

test("offer rows preserve positions, exact values, claims and missing versus empty results", () => {
  const indexes = [index("new",vector),index("old")].map(validateIndex);
  const page = operationPage(indexes,null,2), next = operationPage(indexes,page.nextCursor,2);
  assert.equal(page.rows[1].operation,1);
  assert.deepEqual(page.rows[1].offer,detail);
  const labels = [...page.rows,...next.rows].map(row => offerSummary(row.type,row.offer));
  assert.equal(labels[0],"Not applicable");
  assert.match(labels[1],/Create request.*9007199254740993.*Recorded: Created.*Residual offer.*1 recorded claim.*Seller/);
  assert.match(labels[2],/Delete request.*Deleted \/ no residual offer.*0 recorded claim/);
  assert.match(labels[3],/Rolled back: Created/);
  assert.match(offerSummary(types[1],null),/Unavailable/);
  assert.match(offerSummary(types[1],{...intent,result:null}),/Recorded result unavailable/);
  assert.match(offerSummary(types[1],{...detail,result:{...result,effect:1}}),/Recorded: Updated/);
  const old = operationPage(indexes,next.nextCursor,4);
  assert.equal(old.rows[1].offer,null);
});

test("offer validation rejects mismatched vectors, unsafe numeric conversions and invalid claims", () => {
  for (const value of [
    [detail,detail,...vector.slice(2)],vector.slice(1),
    [null,{...detail,amount_units:9007199254740992},...vector.slice(2)],
    [null,{...detail,offer_id:"9223372036854775808"},...vector.slice(2)],
    [null,{...detail,result:{...result,effect:2}},...vector.slice(2)],
    [null,{...detail,result:{...result,claims:[{...claim,seller:"invalid"}]}},...vector.slice(2)]
  ]) assert.throws(() => validateIndex(index("bad",value)),/Invalid operation offer details/);
});
