import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {claimableBalanceSummary} from "../../web/operation/operation-claimable-balances.mjs";

const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const balance_id = "00000000" + hash;
const create = {source,asset:{kind:"native"},amount:"9007199254740993",claimants:[
  {destination:source,predicate:{kind:"not",children:[{kind:"relative",seconds:"9007199254740993"}]}}],
  result:{code:"CREATE_CLAIMABLE_BALANCE_SUCCESS",status:"rolled-back",balance_id}};
const claim = {source,balance_id,result:{code:"CLAIM_CLAIMABLE_BALANCE_DOES_NOT_EXIST",status:"failed",balance_id:null}};
const clawback = {source,balance_id,result:{code:"CLAWBACK_CLAIMABLE_BALANCE_SUCCESS",status:"success",balance_id:null}};
const vector = [null,create,claim,clawback];
function index(details) {
  return {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"fixture",artifact_sha256:hash,
    ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:
      ["PAYMENT","CREATE_CLAIMABLE_BALANCE","CLAIM_CLAIMABLE_BALANCE","CLAWBACK_CLAIMABLE_BALANCE"]},
      ...(details === undefined ? {} : {transaction_operation_claimable_balances:{[hash]:details}})}]};
}

test("claimable balance details preserve order, full IDs, exact predicates, and rollback status", () => {
  const page = operationPage([validateIndex(index(vector))],null,4);
  const labels = page.rows.map(r => claimableBalanceSummary(r.type,r.claimableBalance));
  assert.equal(labels[0],"Not applicable");
  assert.match(labels[1],/NOT\(before 9007199254740993 seconds after creation\).*Rolled back.*Uncommitted result balance ID/);
  assert.ok(labels[1].includes(balance_id));
  assert.match(labels[2],/Claim request.*Operation failed/);
  assert.match(labels[3],/Clawback request.*Recorded operation success/);
  const old = operationPage([validateIndex(index())],null,4);
  assert.match(claimableBalanceSummary(old.rows[1].type,old.rows[1].claimableBalance),/Unavailable/);
});

test("reject misplaced details, malformed typed IDs, unsafe times, and inconsistent result status", () => {
  for (const details of [
    [create,...vector.slice(1)],vector.slice(1),
    [null,{...create,claimants:[{destination:source,predicate:{kind:"relative",seconds:9007199254740992}}]},claim,clawback],
    [null,create,{...claim,balance_id:hash},clawback],
    [null,{...create,result:{...create.result,status:"failed"}},claim,clawback],
    [null,create,claim,{...clawback,result:{...clawback.result,balance_id}}]
  ]) assert.throws(() => validateIndex(index(details)),/Invalid claimable balance operation details/);
});
