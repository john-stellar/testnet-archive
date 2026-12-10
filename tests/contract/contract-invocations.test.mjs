import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex, indexesForReset} from "../../web/search/search.mjs";
import {contractActivityPage, contractInvocationSummary, contractArgumentSummary} from "../../web/contract/contract-activity.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const other = "CAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQC526";
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32), reset = "2025-06-18";
const type = "INVOKE_HOST_FUNCTION";
const call = (target, functionHex) => ({source, kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",
  target, target_type:"SC_ADDRESS_TYPE_CONTRACT", function_hex:functionHex,
  argument_count:0, authorization_count:0});
const batch = (date, extra) => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:date, source_uri:date, artifact_sha256:hash,
  ledgers:[{sequence:2, transaction_hashes:[hash], contract_addresses:[address,other],
    ...extra}]});
const rows = extra => contractActivityPage([batch(reset,extra)],address).rows;
const reference = {transaction_contract_addresses:{[hash]:[address]}};

test("direct invocations preserve position, exact target, raw symbol fallback, and failed outcome", () => {
  const data = batch(reset,{...reference,transaction_operations:{[hash]:[type,type,type,type,type]},
    transaction_operation_host_functions:{[hash]:[call(address,"6d696e74"),call(other,"6275726e"),
      call(address,"ff"),call(address,"6d696e74"),null]},
    transaction_results:{[hash]:{code:-1,name:"txFAILED"}}});
  const first = contractActivityPage([data],address,null,1);
  const second = contractActivityPage([data],address,first.nextCursor,1);
  const row = second.rows[0];
  assert.equal(row.result.code,-1);
  assert.deepEqual(row.invocationDetails.invocations,[
    {position:0,functionHex:"6d696e74",name:"mint",argumentCount:0,arguments:undefined},
    {position:2,functionHex:"ff",name:"0xff",argumentCount:0,arguments:undefined},
    {position:3,functionHex:"6d696e74",name:"mint",argumentCount:0,arguments:undefined}]);
  assert.match(contractInvocationSummary(row),/Operation 0: mint; Operation 2: 0xff; Operation 3: mint; Invocation metadata incomplete/);
  assert.equal(contractInvocationSummary(first.rows[0]),"—");
  assert.equal(second.nextCursor,null);
  assert.equal(contractActivityPage(indexesForReset([data],"2025-08-14"),address).rows.length,0);
});

test("legacy metadata is unknown; references alone and nonmatching targets are not calls", () => {
  assert.match(contractInvocationSummary(rows(reference)[1]),/metadata incomplete/);
  assert.equal(contractInvocationSummary(rows({...reference,transaction_operations:{[hash]:["PAYMENT"]}})[1]),
    "No recorded direct invocation");
  assert.equal(contractInvocationSummary(rows({...reference,transaction_operations:{[hash]:[type]},
    transaction_operation_host_functions:{[hash]:[call(other,"6275726e")]}})[1]),
    "No recorded direct invocation");
  const direct = rows({transaction_operations:{[hash]:[type]},
    transaction_operation_host_functions:{[hash]:[call(address,"")]}});
  assert.equal(contractInvocationSummary(direct[1]),"Operation 0: 0x");
});

test("argument values belong to the matching invocation, and legacy counts stay visible", () => {
  const row = rows({...reference,transaction_operations:{[hash]:[type,type,type]},
    transaction_operation_host_functions:{[hash]:[
      {...call(address,"6d696e74"),argument_count:2,arguments:[
        {type:"SCV_U64",value:"18446744073709551615"},{type:"SCV_BOOL",value:true}]},
      {...call(other,"6275726e"),argument_count:1,arguments:[{type:"SCV_U32",value:"99"}]},
      {...call(address,"6d696e74"),argument_count:3}
    ]}})[1];
  const summary = contractArgumentSummary(row);
  assert.match(summary,/Operation 0: Argument 0: SCV_U64 18446744073709551615; Argument 1: SCV_BOOL true/);
  assert.match(summary,/Operation 2: 3 argument\(s\); values unavailable/);
  assert.doesNotMatch(summary,/99/);
});
