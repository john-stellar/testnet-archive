import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {operationResultSummary} from "../../web/operation/operation-results.mjs";

const hash = "ab".repeat(32);
const outer = {name:"opINNER",code:0}, inner = {name:"PAYMENT_SUCCESS",code:0};
const applied = {outer,inner,applied:true,effects:[[1,"ACCOUNT",2],[4,"TTL",1]]};
const index = (rows, code = 0) => ({
  schema:"stellar-testnet-search-v1", reset_date:"2025-06-18", source_uri:"fixture", artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:["PAYMENT"]},
    transaction_results:{[hash]:{code,name:code === 0 ? "txSUCCESS" : "txFAILED"}},
    ...(rows === undefined ? {} : {transaction_operation_results:{[hash]:rows}})}]
});

test("operation rows preserve recorded outcomes, distinguish rollback and missing effects", () => {
  const summary = (rows, code) => operationResultSummary(operationPage([validateIndex(index(rows,code))]).rows[0].result);
  assert.match(summary([applied]),/PAYMENT_SUCCESS \(0\).*Updated ACCOUNT: 2; Restored TTL: 1/);
  assert.match(summary([{...applied,effects:[]}]),/No recorded operation-local mutations/);
  assert.match(summary([{...applied,effects:null}]),/metadata unavailable/);
  assert.match(summary([{...applied,applied:false,effects:null}],-1),/Rolled back.*No committed/);
  assert.match(summary([{outer:{name:"opBAD_AUTH",code:-1},inner:null,applied:false,effects:null}],-1),/opBAD_AUTH \(-1\).*not executed/);
  assert.match(summary(undefined),/Unavailable/);
});

test("invalid result vectors and inconsistent effects are rejected", () => {
  for (const rows of [[], [null], [{...applied,effects:[[3,"ACCOUNT",1]]}],
    [{...applied,effects:[[1,"ACCOUNT",1],[1,"ACCOUNT",2]]}],
    [{...applied,effects:[[1,"ACCOUNT",0]]}], [{...applied,applied:false}],
    [{...applied,inner:null}], [{...applied,outer:{name:"<script>",code:0}}]]) {
    assert.throws(() => validateIndex(index(rows)),/Invalid operation results/);
  }
  assert.throws(() => validateIndex(index([applied],-1)),/Invalid operation results/);
});
