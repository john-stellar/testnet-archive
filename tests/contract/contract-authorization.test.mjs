import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {contractActivityPage,contractReferenceStatus} from "../../web/contract/contract-activity.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32);
const host = {source,kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",target:address,
  target_type:"SC_ADDRESS_TYPE_CONTRACT",function_hex:"6d696e74",argument_count:0,authorization_count:2};
const target = {type:"SC_ADDRESS_TYPE_CONTRACT",address};
const root = {parent:null,kind:"SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN",
  child_count:1,target,function_hex:"6d696e74",argument_count:0};
const leaf = {...root,parent:0,child_count:0};
const entry = {credentials:"SOROBAN_CREDENTIALS_SOURCE_ACCOUNT",invocations:[root,leaf]};
const signed = {credentials:"SOROBAN_CREDENTIALS_ADDRESS",authorizer:target,nonce:"-9223372036854775808",
  expiration_ledger:12345,signature_type:"SCV_VOID",invocations:[{...root,child_count:0}]};
const map = entries => ({transaction_operation_authorizations:{[hash]:[entries]}});
const batch = extra => validateIndex({schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
  source_uri:"archive",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
    contract_addresses:[address],transaction_contract_addresses:{[hash]:[address]},
    transaction_operations:{[hash]:["INVOKE_HOST_FUNCTION"]},
    transaction_operation_host_functions:{[hash]:[host]},
    transaction_results:{[hash]:{code:-1,name:"txFAILED"}},...extra}]});
const status = index => contractReferenceStatus(contractActivityPage([index],address).rows[1]);

test("display submitted authorization even on failed transactions without verifying it",()=>{
  const index = batch(map([entry,signed]));
  const text = status(index);
  assert.match(text,/Failed transaction/);
  assert.match(text,/submitted authorization \(not verified\).*Source account/);
  assert.match(text,/node 1 \(parent 0\)/);
  assert.match(text,/nonce -9223372036854775808, signature expiration ledger 12345/);
  assert.match(text,/signature type SCV_VOID/);
  assert.match(status(batch({})),/2 entry\/entries; details unavailable/);
  assert.doesNotMatch(contractReferenceStatus(contractActivityPage([index],address).rows[0]),/authorization/);
});

test("reject mismatched counts, invalid tree order, and lossy nonce values",()=>{
  for(const extra of [
    map([entry]),map([entry,{...signed,nonce:9223372036854775808}]),
    map([entry,{...signed,nonce:"9223372036854775808"}]),
    map([{...entry,invocations:[root,{...leaf,parent:1}]},signed]),
    map([{...entry,invocations:[root]},signed]),
    map([entry,{...signed,authorizer:{...target,address:source}}])
  ]) assert.throws(()=>batch(extra),/Invalid contract authorization/);
});

test("bounded entry and invocation previews explicitly indicate omissions",()=>{
  const index = batch({...map(Array(8).fill({...entry,invocations:[
    {...root,child_count:20},...Array(15).fill(leaf)]})),
    transaction_operation_host_functions:{[hash]:[{...host,authorization_count:10}]}});
  assert.match(status(index),/Tree preview truncated/);
  assert.match(status(index),/Showing 8 of 10 entries/);
});
