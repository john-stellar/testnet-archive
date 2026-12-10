import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {contractActivityPage} from "../../web/contract/contract-activity.mjs";
import {contractStorageSummary} from "../../web/contract/contract-storage.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const other = "CAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQC526";
const hash = "ab".repeat(32);
const change = {address,scope:"operation",operation_index:0,stream_index:2,change_index:0,
  change_type:1,durability:1,key_xdr:"0000000300000063",value_xdr:"000000030000002a"};
const batch = (rows,extra = {}) => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:"2025-06-18",source_uri:"archive",artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],contract_addresses:[address,other],
    transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
    ...(rows === undefined ? {} : {transaction_contract_storage:{[hash]:rows}}),...extra}]});
const summary = index => contractStorageSummary(contractActivityPage([index],address).rows[1]);

test("storage-only references retain order and isolate contract ownership",()=>{
  const rows = [change,{...change,address:other,change_index:1},
    {...change,change_type:2,value_xdr:null,change_index:2}];
  const index = batch(rows);
  const activity = contractActivityPage([index],address).rows;
  assert.equal(activity.length,2);
  assert.equal(contractStorageSummary(activity[0]),"—");
  assert.match(summary(index),/Updated persistent.*operation 0, stream 2, change 0.*Key: SCV_U32 99.*Recorded value: SCV_U32 42/);
  assert.match(summary(index),/Removed persistent.*change 2.*No new value/);
  assert.doesNotMatch(summary(index),/change 1/);
  assert.deepEqual(activity[1].storage,[rows[0],rows[2]]);
});

test("legacy, empty, and bounded previews are distinct",()=>{
  const refs = {transaction_contract_addresses:{[hash]:[address]}};
  assert.match(summary(batch(undefined,refs)),/unavailable/);
  assert.match(summary(batch([],refs)),/No recorded storage changes/);
  const large = "0000000d00000200"+"ab".repeat(512);
  const rows = Array.from({length:17},(_,i)=>({...change,change_index:i,value_xdr:large}));
  assert.match(summary(batch(rows)),/Oversized SCVal XDR: 520 bytes/);
  assert.match(summary(batch(rows)),/Showing 16 of 17/);
});

test("reject invalid mutation evidence",()=>{
  for (const row of [{...change,address:"Cbad"},{...change,change_type:3},
    {...change,durability:2},{...change,scope:"upgrade"},{...change,operation_index:null},
    {...change,value_xdr:null},{...change,change_type:2},{...change,key_xdr:"00"}]) {
    assert.throws(()=>batch([row]),/Invalid contract storage/);
  }
  assert.throws(()=>batch([change,change]),/Invalid contract storage/);
  assert.throws(()=>batch([change],{transaction_results:{[hash]:{code:-1,name:"txFAILED"}}}),/Invalid contract storage/);
  assert.throws(()=>batch([change],{transaction_hashes:[hash,hash]}),/Invalid contract storage/);
});
