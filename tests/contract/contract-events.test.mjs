import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex,indexesForReset} from "../../web/search/search.mjs";
import {contractActivityPage} from "../../web/contract/contract-activity.mjs";
import {contractEventSummary} from "../../web/contract/contract-events.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const other = "CAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQC526";
const hash = "ab".repeat(32);
const topic = {xdr_hex:"0000000f000000046d696e74"};
const event = {address,event_index:1,type:1,source:"operation",source_index:0,
  operation_index:2,stage:null,topics:[topic,topic],data:{xdr_hex:"000000050020000000000001"}};
const batch = (events, reset = "2025-06-18", extra = {}) => validateIndex({
  schema:"stellar-testnet-search-v1",reset_date:reset,source_uri:"archive",artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],contract_addresses:[address,other],
    ...(events === undefined ? {} : {transaction_contract_events:{[hash]:events}}),...extra}]});
const activity = index => contractActivityPage([index],address).rows;

test("recorded emitters create transaction activity without submitted invocation evidence",()=>{
  const index = batch([event,{...event,address:other,event_index:2},{...event,event_index:3}]);
  const rows = activity(index);
  assert.equal(rows.length,2);
  assert.equal(contractEventSummary(rows[0]),"—");
  const summary = contractEventSummary(rows[1]);
  assert.match(summary,/Event 1 .*operation 2.*Topic 0: SCV_SYMBOL "mint"; Topic 1: SCV_SYMBOL "mint"/);
  assert.match(summary,/SCV_U64 9007199254740993/);
  assert.match(summary,/Event 3 /);
  assert.doesNotMatch(summary,/Event 2 /);
  assert.equal(contractActivityPage(indexesForReset([index],"2025-08-14"),address).rows.length,0);
});

test("legacy metadata, empty vectors and bounded values remain distinct",()=>{
  const reference = {transaction_contract_addresses:{[hash]:[address]}};
  assert.match(contractEventSummary(activity(batch(undefined,undefined,reference))[1]),/unavailable/);
  assert.match(contractEventSummary(activity(batch([],undefined,reference))[1]),/No recorded events/);
  const oversized = {type:"SCV_BYTES",xdr_bytes:520,sha256:hash};
  const repeated = Array.from({length:17},(_,i)=>({...event,event_index:i,data:oversized,
    topics:Array(17).fill(topic)}));
  const summary = contractEventSummary(activity(batch(repeated))[1]);
  assert.match(summary,/Showing 16 of 17 topics/);
  assert.match(summary,/oversized XDR: 520 bytes/);
  assert.match(summary,/original value XDR unavailable in this event projection/);
  assert.match(summary,/Showing 16 of 17 events/);
});

test("reject invalid event positions, diagnostic types, emitter addresses, and SCVal encodings",()=>{
  for (const events of [[event,event],[{...event,type:2}],[{...event,address:"Cbad"}],
    [{...event,operation_index:null}],[{...event,stage:1}],[{...event,topics:[{xdr_hex:"00"}]}]]) {
    assert.throws(()=>batch(events),/Invalid contract event/);
  }
  assert.throws(()=>batch([event],undefined,{transaction_hashes:[hash,hash]}),/Invalid contract event/);
});

test("retain complete large topic and data XDR without expanding the decoded preview",()=>{
  const raw = "0000000d00000200" + "ab".repeat(512);
  const data = "0000000e00000204" + "61626364".repeat(129);
  const recorded = {...event,topics:[{xdr_hex:raw},{xdr_hex:raw}],data:{xdr_hex:data}};
  const index = batch([recorded]);
  const row = activity(index)[1];
  assert.deepEqual(row.events[0],recorded);
  assert.match(contractEventSummary(row),/Topic 0: Oversized XDR: 520 bytes; full original XDR retained in local index/);
  assert.match(contractEventSummary(row),/Data: Oversized XDR: 524 bytes; full original XDR retained in local index/);
  assert.ok(!contractEventSummary(row).includes(raw));
  for (const bad of [raw+"00",raw.slice(0,-1)+"g",raw.toUpperCase(),raw+"\n"]) {
    assert.throws(()=>batch([{...recorded,data:{xdr_hex:bad}}]),/Invalid contract event/);
  }
});

test("distinguish committed system and contract events from all diagnostic observations",()=>{
  const diagnostic = {address,diagnostic_index:0,type:1,in_successful_contract_call:false,
    topics:[topic],data:event.data};
  const diagnostics = [diagnostic,{...diagnostic,diagnostic_index:1,type:0,in_successful_contract_call:true},
    {...diagnostic,diagnostic_index:2,type:2},{...diagnostic,diagnostic_index:3,address:other}];
  const extra = {transaction_contract_diagnostics:{[hash]:diagnostics}};
  const row = activity(batch([{...event,type:0},{...event,event_index:2}],undefined,extra))[1];
  const summary = contractEventSummary(row);
  assert.match(summary,/Event 1 \(system,/);
  assert.match(summary,/Event 2 \(contract,/);
  assert.match(summary,/Diagnostic 0 \(embedded contract event, successful contract call: no; not committed event evidence\)/);
  assert.match(summary,/Diagnostic 1 \(embedded system event, successful contract call: yes; not committed event evidence\)/);
  assert.match(summary,/Diagnostic 2 \(embedded diagnostic event/);
  assert.doesNotMatch(summary,/Diagnostic 3 /);
  assert.equal(row.events.length,2);
  assert.equal(row.diagnostics.length,3);
  const diagnosticOnly = activity(batch([],undefined,extra))[1];
  assert.match(contractEventSummary(diagnosticOnly),/No recorded events.*Diagnostic 0/);
  assert.match(contractEventSummary(activity(batch([event]))[1]),/Diagnostic metadata unavailable/);
  assert.match(contractEventSummary(activity(batch([event],undefined,
    {transaction_contract_diagnostics:{[hash]:[]}}))[1]),/No recorded diagnostic observations/);
  for (const bad of [{...diagnostic,type:3},{...diagnostic,in_successful_contract_call:1},
    {...diagnostic,diagnostic_index:-1},{...diagnostic,address:"Cbad"},
    {...diagnostic,topics:[{xdr_hex:"00"}]}]) {
    assert.throws(()=>batch([],undefined,{transaction_contract_diagnostics:{[hash]:[bad]}}),/Invalid contract event/);
  }
  assert.throws(()=>batch([],undefined,{transaction_contract_diagnostics:{[hash]:[diagnostic,diagnostic]}}),/Invalid contract event/);
});

test("source recording status is independent of contract-address filtering",()=>{
  const diagnostic = {address:other,diagnostic_index:1,type:2,in_successful_contract_call:false,
    topics:[topic],data:event.data};
  const summary = (field,rows) => contractEventSummary(activity(batch([event],undefined,{
    ...(field === undefined ? {} : {transaction_diagnostic_availability:{[hash]:field}}),
    ...(rows === undefined ? {} : {transaction_contract_diagnostics:{[hash]:rows}})
  }))[1]);
  assert.match(summary({state:"available",count:3},[diagnostic]),
    /Source diagnostics recorded: yes \(3 transaction-wide\).*No recorded diagnostic observations from this contract/);
  assert.match(summary({state:"available",count:1},[]),/Source diagnostics recorded: yes \(1 transaction-wide\)/);
  assert.match(summary({state:"available",count:0},[]),/empty vector; collection setting unknown/);
  assert.match(summary({state:"unsupported",count:null},undefined),/unsupported by transaction metadata version/);
  assert.match(summary({state:"not_applicable",count:null},[]),/absent \(no Soroban metadata\)/);
  assert.match(summary(undefined,[]),/Source diagnostic recording unknown/);
  assert.match(summary(undefined,undefined),/Source diagnostic recording unknown/);
  assert.match(summary(undefined,[diagnostic]),/Source diagnostics recorded: yes \(total unknown/);
  for (const [field,rows] of [[{state:"available",count:1},[diagnostic]],
    [{state:"available",count:0},undefined],[{state:"available",count:-1},[]],
    [{state:"unsupported",count:0},[]],[{state:"not_applicable",count:null},[diagnostic]],
    [{state:"invented",count:null},[]]]) {
    assert.throws(()=>summary(field,rows),/Invalid contract event/);
  }
});
