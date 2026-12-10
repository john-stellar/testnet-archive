import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {trustlineSummary} from "../../web/operation/operation-trustlines.mjs";

const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const asset = {kind:"credit",code_hex:"55534400",issuer:source};
const change = {account:source,asset,change_index:1,change:1,
  before:{limit:"9007199254740993",flags:1},after:{limit:"9007199254740993",flags:2}};
const row = {source,trustor:source,asset,set_flags:2,clear_flags:1,status:"success",
  changes:{count:1,rows:[change]}};
const vector = [null,{source,asset:{kind:"pool",pool_id:hash},limit:"0",status:"unavailable",changes:null},
  {source,trustor:source,code_hex:"55534400",authorize:2,status:"rolled-back",changes:null},row];
function index(name,details) {
  return {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:name,artifact_sha256:hash,
    ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:
      ["PAYMENT","CHANGE_TRUST","ALLOW_TRUST","SET_TRUST_LINE_FLAGS"]},
      ...(details === undefined ? {} : {transaction_operation_trustlines:{[hash]:details}})}]};
}

test("trustline display preserves exact limits, masks, and recorded authorization transitions", () => {
  const indexes = [index("new",vector),index("legacy")].map(validateIndex);
  const page = operationPage(indexes,null,4);
  assert.deepEqual(page.rows[3].trustline,row);
  const labels = page.rows.map(r => trustlineSummary(r.type,r.trustline));
  assert.equal(labels[0],"Not applicable");
  assert.match(labels[1],/Pool shares.*Removal request.*Recorded result unavailable/);
  assert.match(labels[2],/authorize to maintain liabilities.*Rolled back/);
  assert.match(labels[3],/Set flags 0x2.*Clear flags 0x1.*900719925\.4740993.*authorized.*→.*maintain liabilities/);
  assert.match(trustlineSummary("SET_TRUST_LINE_FLAGS",{...row,set_flags:0x80000000}),/unknown bits 0x80000000/);
  assert.match(trustlineSummary("SET_TRUST_LINE_FLAGS",{...row,changes:{count:0,rows:[]}}),/0 recorded trustline mutation/);
  assert.match(trustlineSummary("SET_TRUST_LINE_FLAGS",{...row,changes:null}),/changes unavailable/);
  const legacy = operationPage(indexes,page.nextCursor,4);
  assert.match(trustlineSummary(legacy.rows[3].type,legacy.rows[3].trustline),/Unavailable/);
});

test("trustline vector rejects unsafe, misplaced, and inconsistent recorded details", () => {
  for (const details of [
    [row,...vector.slice(1)], vector.slice(1),
    [...vector.slice(0,3),{...row,clear_flags:-1}],
    [...vector.slice(0,3),{...row,status:"rolled-back"}],
    [...vector.slice(0,3),{...row,changes:{count:2,rows:[change]}}],
    [...vector.slice(0,3),{...row,changes:{count:1,rows:[{...change,after:null}]}}],
    [...vector.slice(0,3),{...row,changes:{count:1,rows:[{...change,before:{limit:9007199254740992,flags:1}}]}}]
  ]) assert.throws(() => validateIndex(index("bad",details)),/Invalid operation trustline details/);
});
