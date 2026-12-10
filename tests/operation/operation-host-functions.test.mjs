import assert from "node:assert/strict";
import test from "node:test";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {hostFunctionSummary} from "../../web/operation/operation-host-functions.mjs";

const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const target = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const type = "INVOKE_HOST_FUNCTION", common = {source,authorization_count:0};
const call = {...common,kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",target,
  target_type:"SC_ADDRESS_TYPE_CONTRACT",function_hex:"6d696e74",argument_count:1};
const upload = {...common,kind:"HOST_FUNCTION_TYPE_UPLOAD_CONTRACT_WASM",wasm_sha256:hash,wasm_bytes:3};
const create = {...common,kind:"HOST_FUNCTION_TYPE_CREATE_CONTRACT",derived_contract:target,
  executable_type:"CONTRACT_EXECUTABLE_STELLAR_ASSET",preimage_type:"CONTRACT_ID_PREIMAGE_FROM_ASSET",
  constructor_argument_count:0,asset:{kind:"native"}};
const createV2 = {...common,kind:"HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2",derived_contract:target,
  executable_type:"CONTRACT_EXECUTABLE_WASM",preimage_type:"CONTRACT_ID_PREIMAGE_FROM_ADDRESS",
  constructor_argument_count:2,deployer_xdr:"AAAAAQ==",salt:hash,wasm_sha256:hash};
const index = (types, details) => ({schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
  source_uri:"source",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
    transaction_operations:{[hash]:types},
    ...(details === undefined ? {} : {transaction_operation_host_functions:{[hash]:details}})}]});

test("display each submitted host-function variant in original order", () => {
  const data = validateIndex(index([type,"PAYMENT",type,type,type],[call,null,upload,create,createV2]));
  const first = operationPage([data],null,1), next = operationPage([data],first.nextCursor,4);
  assert.deepEqual(first.rows[0].hostFunction,call);
  assert.match(hostFunctionSummary(type,call),/Function: mint; Arguments: 1; Authorization entries: 0/);
  assert.equal(hostFunctionSummary(next.rows[0].type,next.rows[0].hostFunction),"Not applicable");
  assert.match(hostFunctionSummary(type,next.rows[1].hostFunction),/Wasm bytes: 3/);
  assert.match(hostFunctionSummary(type,next.rows[2].hostFunction),/Derived contract \(Testnet\):.*Asset: XLM/);
  assert.match(hostFunctionSummary(type,next.rows[3].hostFunction),/Constructor arguments: 2/);
  assert.match(hostFunctionSummary(type,operationPage([validateIndex(index([type]))]).rows[0].hostFunction),/Unavailable/);
});

test("reject malformed or misassociated host-function rows", () => {
  for (const row of [{...call,target:"invalid"},{...call,function_hex:"ff0"},{...call,argument_count:-1},
    {...call,authorization_count:"0"},{...upload,wasm_sha256:"ff"},{...upload,wasm_bytes:2**32},
    {...create,constructor_argument_count:1},{...createV2,salt:"ff"},{...createV2,extra:true}]) {
    assert.throws(() => validateIndex(index([type],[row])),/Invalid operation host functions/);
  }
  assert.throws(() => validateIndex(index(["PAYMENT"],[call])),/Invalid operation host functions/);
  assert.throws(() => validateIndex(index([type],[])),/Invalid operation host functions/);
});
