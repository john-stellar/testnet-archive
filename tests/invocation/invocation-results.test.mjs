import test from "node:test";
import assert from "node:assert/strict";
import {decodeInvocationResult} from "../../web/invocation/invocation-results.mjs";
import {validateIndex} from "../../web/search/search.mjs";
import {contractActivityPage, contractReferenceStatus} from "../../web/contract/contract-activity.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32);
const host = {source, kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT", target:address,
  target_type:"SC_ADDRESS_TYPE_CONTRACT", function_hex:"6d696e74",
  argument_count:0, authorization_count:0};
const batch = extra => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:"2025-06-18", source_uri:"archive", artifact_sha256:hash,
  ledgers:[{sequence:2, transaction_hashes:[hash], contract_addresses:[address],
    transaction_contract_addresses:{[hash]:[address]},
    transaction_operations:{[hash]:["INVOKE_HOST_FUNCTION"]},
    transaction_operation_host_functions:{[hash]:[host]},
    transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
    transaction_operation_results:{[hash]:[{outer:{name:"opINNER",code:0},
      inner:{name:"INVOKE_HOST_FUNCTION_SUCCESS",code:0},applied:true,effects:null}]},
    ...extra}]});
const result = raw => ({transaction_invocation_results:{[hash]:{xdr_hex:raw}}});
const status = index => contractReferenceStatus(contractActivityPage([index],address).rows[1]);

test("decode exact integers, void, strings, addresses, and ordered collections", () => {
  assert.equal(decodeInvocationResult("00000001"),"SCV_VOID");
  assert.equal(decodeInvocationResult("00000000"+"00000000"),"SCV_BOOL false");
  assert.equal(decodeInvocationResult("00000005"+"ffffffffffffffff"),"SCV_U64 18446744073709551615");
  assert.equal(decodeInvocationResult("0000000c"+"ff".repeat(32)),"SCV_I256 -1");
  assert.equal(decodeInvocationResult("0000000e0000000361626300"),'SCV_STRING "abc"');
  assert.equal(decodeInvocationResult("0000001200000001"+"00".repeat(32)),"SCV_ADDRESS "+address);
  assert.equal(decodeInvocationResult("000000110000000100000001000000030000000700000001"),
    "SCV_MAP {SCV_U32 7: SCV_VOID}");
  assert.match(decodeInvocationResult("00000013"),/raw XDR/);
  for (const bad of ["00000000","0000000000000002","0000000100000000",
    "0000000e0000000161000001","0000001000000001ffffffff"]) {
    assert.throws(()=>decodeInvocationResult(bad),/Invalid invocation result/);
  }
});

test("return is displayed on the matching transaction only; missing and failed are distinct", () => {
  const index = batch(result("00000005ffffffffffffffff"));
  assert.match(status(index),/Operation 0 return: SCV_U64 18446744073709551615/);
  assert.match(status(batch({})),/return: Unavailable/);
  assert.match(status(batch({transaction_results:{[hash]:{code:-1,name:"txFAILED"}},
    transaction_operation_results:{[hash]:[{outer:{name:"opINNER",code:0},
      inner:{name:"INVOKE_HOST_FUNCTION_TRAPPED",code:-2},applied:false,effects:null}]}})),
    /Not applied — no committed return value/);
  assert.match(status(batch({transaction_invocation_results:{[hash]:{type:"SCV_BYTES",
    xdr_bytes:524,sha256:hash}}})),/oversized return XDR: 524 bytes/);
  assert.doesNotMatch(contractReferenceStatus(contractActivityPage([index],address).rows[0]),/return:/);
});

test("reject malformed or misattributed indexed results", () => {
  for (const extra of [
    result("00000000"),
    {...result("00000001"),transaction_results:{[hash]:{code:-1,name:"txFAILED"}}},
    {...result("00000001"),transaction_operation_results:{}},
    {...result("00000001"),transaction_operation_host_functions:{[hash]:[null]}},
    {...result("00000001"),transaction_hashes:[hash,hash]},
    {transaction_invocation_results:{["cd".repeat(32)]:{xdr_hex:"00000001"}}}
  ]) assert.throws(()=>batch(extra),/Invalid/);
});
