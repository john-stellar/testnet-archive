import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {contractRecordExport} from "../../web/contract/contract-download.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const other = "CAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQC526";
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32);
const host = target => ({source,kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",target,
  target_type:"SC_ADDRESS_TYPE_CONTRACT",function_hex:"6d696e74",argument_count:0,authorization_count:0});
const event = (address,event_index) => ({address,event_index,type:1,source:"soroban",
  source_index:event_index,operation_index:null,stage:null,topics:[{xdr_hex:"0000000f000000046d696e74"}],
  data:{xdr_hex:"0000000d00000200"+"ab".repeat(512)}});
const diagnostic = {address,diagnostic_index:1,type:2,in_successful_contract_call:false,
  topics:[],data:{xdr_hex:"00000001"}};
const batch = (extra = {}, reset_date = "2025-06-18", source_uri = "archive") =>
  validateIndex({schema:"stellar-testnet-search-v1",reset_date,source_uri,artifact_sha256:hash,
    ledgers:[{sequence:2,transaction_hashes:[hash],contract_addresses:[address,other],
      transaction_contract_addresses:{[hash]:[address]},...extra}]});

test("export full event records with reset and source identity, exact XDR, and diagnostic separation",()=>{
  const events = Array.from({length:18},(_,i)=>event(address,i));
  events.splice(1,0,event(other,1));
  // Keep original event positions strictly ordered across both contracts.
  events.forEach((row,i)=>{row.event_index=i;row.source_index=i;});
  const index = batch({transaction_contract_events:{[hash]:events},
    transaction_contract_diagnostics:{[hash]:[diagnostic]},
    transaction_diagnostic_availability:{[hash]:{state:"available",count:4}}});
  const row = contractRecordExport(index,2,0,address);
  assert.equal(row.reset_date,"2025-06-18");
  assert.equal(row.source_uri,"archive");
  assert.equal(row.artifact_sha256,hash);
  assert.equal(row.transaction_position,0);
  assert.deepEqual(row.events,events.filter(e=>e.address===address));
  assert.equal(row.events.length,18);
  assert.deepEqual(row.diagnostics,[diagnostic]);
  assert.equal(row.diagnostic_availability.count,4);
  assert.equal(row.verification,"not_checked");
  assert.deepEqual(row.invocations,[]);
  assert.equal(row.invocation_metadata_complete,false);
  const otherReset = contractRecordExport(batch({},"2025-08-14","other-source"),2,0,address);
  assert.equal(otherReset.reset_date,"2025-08-14");
  assert.equal(otherReset.source_uri,"other-source");
  assert.equal(otherReset.events,null);
  assert.equal(otherReset.diagnostics,null);
  assert.equal(otherReset.transaction_wide_xdr,null);
});

test("export only direct matching calls, preserving positions, outcomes, and source XDR",()=>{
  const type = "INVOKE_HOST_FUNCTION";
  const xdr = {envelope_xdr:"AAAAAA==",result_xdr:"AAAAAA==",metadata_xdr:"AAAAAA=="};
  const operation = {outer:{name:"opINNER",code:0},inner:{name:"INVOKE_HOST_FUNCTION_TRAPPED",code:-2},
    applied:false,effects:null};
  const index = batch({transaction_operations:{[hash]:[type,type,type]},
    transaction_operation_host_functions:{[hash]:[host(address),host(other),host(address)]},
    transaction_results:{[hash]:{code:-1,name:"txFAILED"}},
    transaction_operation_results:{[hash]:[operation,operation,operation]},
    transaction_xdr:{[hash]:xdr}});
  const row = contractRecordExport(index,2,0,address);
  assert.equal(row.invocation_metadata_complete,true);
  assert.deepEqual(row.invocations.map(i=>i.operation_index),[0,2]);
  assert.equal(row.invocations[0].submitted_host_function.target,address);
  assert.equal(row.invocations[0].operation_result.applied,false);
  assert.equal(row.invocations[0].return_value,null);
  assert.deepEqual(row.transaction_wide_xdr,xdr);
  assert.equal(row.transaction_result.code,-1);
  assert.throws(()=>contractRecordExport(index,3,0,address),/matching transaction/);
  assert.throws(()=>contractRecordExport(index,2,-1,address),/matching transaction/);
  assert.throws(()=>contractRecordExport(batch(),2,0,other),/No matching contract/);
});

test("preserve successful return projections without claiming omitted XDR",()=>{
  const index = batch({transaction_operations:{[hash]:["INVOKE_HOST_FUNCTION"]},
    transaction_operation_host_functions:{[hash]:[host(address)]},
    transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
    transaction_operation_results:{[hash]:[{outer:{name:"opINNER",code:0},
      inner:{name:"INVOKE_HOST_FUNCTION_SUCCESS",code:0},applied:true,effects:null}]},
    transaction_invocation_results:{[hash]:{type:"SCV_BYTES",xdr_bytes:524,sha256:hash}}});
  const row = contractRecordExport(index,2,0,address);
  assert.deepEqual(row.invocations[0].return_value,{type:"SCV_BYTES",xdr_bytes:524,sha256:hash});
  assert.equal(row.invocations[0].operation_result.applied,true);
});
