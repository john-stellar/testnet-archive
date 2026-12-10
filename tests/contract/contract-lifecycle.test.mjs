import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {contractActivityPage} from "../../web/contract/contract-activity.mjs";
import {contractLifecycleSummary} from "../../web/contract/contract-lifecycle.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const other = "CAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQC526";
const hash = "ab".repeat(32);
const key_xdr = "0000000600000001"+"00".repeat(32)+"000000030000006300000001";
const row = {address,durability:1,key_xdr,key_hash:"cd".repeat(32),kind:"ttl_updated",
  transaction_hash:hash,scope:"operation",stream_index:2,operation_index:0,
  change_index:1,before:100,after:200};
const eviction = {...row,kind:"evicted_data",transaction_hash:null,scope:"eviction",
  stream_index:null,operation_index:null,change_index:0,before:null,after:null};
const batch = (rows,extra={}) => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:"2025-06-18",source_uri:"archive",artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],contract_addresses:[address,other],
    transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
    ...(rows===undefined?{}:{contract_lifecycle:rows}),...extra}]});

test("ledger-wide evictions and TTL-only transactions remain distinct and paginated",()=>{
  const index = batch([row,{...row,address:other,change_index:2},eviction]);
  const first = contractActivityPage([index],address,null,1);
  assert.match(contractLifecycleSummary(first.rows[0]),/Persistent data archived.*eviction vector position 0/);
  const second = contractActivityPage([index],address,first.nextCursor,1);
  assert.equal(second.rows[0].hash,hash);
  assert.deepEqual(second.rows[0].lifecycle,[row]);
  assert.match(contractLifecycleSummary(second.rows[0]),/TTL updated.*Prior live-until ledger: 100.*Recorded live-until ledger: 200/);
  assert.equal(second.nextCursor,null);
  assert.match(contractLifecycleSummary(contractActivityPage([batch(undefined)],address).rows[0]),/unavailable/);
  assert.match(contractLifecycleSummary(contractActivityPage([batch([])],address).rows[0]),/No recorded matching/);
});

test("reject malformed lifecycle evidence",()=>{
  for (const change of [{...row,key_hash:"bad"},{...row,address:"Cbad"},
    {...row,after:null},{...row,before:-1},{...row,operation_index:null},
    {...row,transaction_hash:null},{...row,kind:"evicted_data"},{...eviction,transaction_hash:hash},
    {...eviction,after:10},{...row,key_xdr:"00"},{...row,durability:0}]) {
    assert.throws(()=>batch([change]),/Invalid contract lifecycle/);
  }
  assert.throws(()=>batch([row,row]),/Invalid contract lifecycle/);
  assert.throws(()=>batch([row],{transaction_results:{[hash]:{code:-1,name:"txFAILED"}}}),/Invalid contract lifecycle/);
});
