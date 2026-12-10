import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex,indexesForReset} from "../../web/search/search.mjs";
import {contractAddress,contractActivityPage,contractReferenceStatus} from "../../web/contract/contract-activity.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const hash = "ab".repeat(32), other = "cd".repeat(32);
const batch = (reset, source, ledgers) => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:reset, source_uri:source, artifact_sha256:hash, ledgers});
const ledger = (sequence, extra = {}) => ({sequence,transaction_hashes:[hash,other],
  contract_addresses:[address], ...extra});

test("contract search preserves reset, source and processing positions across pages", () => {
  const old = "2025-06-18", recent = "2025-08-14";
  const rows = {transaction_contract_addresses:{[hash]:[],[other]:[address]},
    transaction_results:{[other]:{name:"txFAILED",code:-1}}};
  const indexes = [batch(old,"first",[ledger(2,rows),ledger(3,{contract_addresses:[]})]),
    batch(old,"overlap",[ledger(2)]),batch(recent,"recent",[ledger(2,rows)])];
  const seen = [];
  let cursor = null;
  do {
    const page = contractActivityPage(indexes,address,cursor,1);
    seen.push(...page.rows);
    cursor = page.nextCursor;
  } while (cursor);
  assert.deepEqual(seen.map(r=>[r.reset,r.source,r.position,r.hash]),[
    [recent,"recent",-1,null],[recent,"recent",1,other],
    [old,"first",-1,null],[old,"first",1,other],[old,"overlap",-1,null]]);
  assert.match(contractReferenceStatus(seen[1]),/Failed transaction.*txFAILED/);
  assert.match(contractReferenceStatus(seen[4]),/incomplete/);
  assert.equal(contractActivityPage(indexesForReset(indexes,recent),address).rows.length,2);
  assert.equal(contractActivityPage([],address).rows.length,0);
});

test("contract queries and transaction references are validated", () => {
  assert.equal(contractAddress(" "+address+" "),address);
  for (const value of [hash,"2",address.slice(0,-1)+"A","GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"])
    assert.throws(()=>contractAddress(value),/valid Stellar C/);
  for (const map of [null,[],{[hash]:[address,address]},{[hash]:[hash]},
    {[hash.toUpperCase()]:[address]},{["ef".repeat(32)]:[address]}]) {
    assert.throws(()=>batch("2025-06-18","bad",[ledger(2,{transaction_contract_addresses:map})]),/Invalid transaction contract/);
  }
  assert.throws(()=>batch("2025-06-18","bad",[ledger(2,{transaction_hashes:[hash,hash],
    transaction_contract_addresses:{[hash]:[address]}})]),/Invalid transaction contract/);
  assert.throws(()=>batch("2025-06-18","bad",[ledger(2,{contract_addresses:[],
    transaction_contract_addresses:{[hash]:[address]}})]),/Invalid transaction contract/);
});

test("creation activity includes derived-only attempts, nested deployments, and unknown outcomes", () => {
  const create = {source:"GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF",
    kind:"HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2", authorization_count:0,
    derived_contract:address, preimage_type:"CONTRACT_ID_PREIMAGE_FROM_ADDRESS",
    executable_type:"CONTRACT_EXECUTABLE_WASM", constructor_argument_count:1,
    deployer_xdr:"AAAAAAAAAAA=", salt:hash, wasm_sha256:other};
  const tx = {transaction_operations:{[hash]:["INVOKE_HOST_FUNCTION"]},
    transaction_operation_host_functions:{[hash]:[create]}};
  const indexes = [batch("2025-06-18","old",[ledger(2,{...tx,contract_addresses:[],
    transaction_results:{[hash]:{name:"txFAILED",code:-1}}})]),
    batch("2025-08-14","new",[ledger(2,{...tx,
      transaction_results:{[hash]:{name:"txSUCCESS",code:0},[other]:{name:"txSUCCESS",code:0}},
      transaction_operation_results:{[hash]:[{outer:{name:"opINNER",code:0},
        inner:{name:"INVOKE_HOST_FUNCTION_SUCCESS",code:0},applied:true,effects:null}]},
      transaction_contract_deployments:{[other]:[{address,operation_index:0,change_index:2}]}})]),
    batch("2025-06-18","unknown",[ledger(3,{...tx,contract_addresses:[]})])];
  const all = [];
  let cursor = null;
  do {
    const page = contractActivityPage(indexes,address,cursor,1);
    all.push(...page.rows);
    cursor = page.nextCursor;
  } while (cursor);
  assert.equal(all.length,5);
  assert.match(contractReferenceStatus(all[1]),/create-contract-v2.*Applied.*Wasm SHA-256/);
  assert.match(contractReferenceStatus(all[2]),/Recorded contract instance creation.*change 2/);
  assert.match(contractReferenceStatus(all[3]),/Application outcome unavailable/);
  assert.match(contractReferenceStatus(all[4]),/Not applied/);
  assert.equal(all[4].kind,"Creation / deployment activity");
});

test("deployment evidence must have a successful unique transaction and a typed contract address", () => {
  const row = {address,operation_index:0,change_index:0};
  const ok = {transaction_results:{[hash]:{name:"txSUCCESS",code:0}}};
  for (const extra of [
    {transaction_contract_deployments:{[hash]:[row]}},
    {...ok,transaction_contract_deployments:{[hash]:[row,row]}},
    {...ok,contract_addresses:[],transaction_contract_deployments:{[hash]:[row]}},
    {...ok,transaction_contract_deployments:{[hash]:[{...row,operation_index:-1}]}},
    {...ok,transaction_contract_deployments:{[other]:[row]}}
  ]) assert.throws(()=>batch("2025-06-18","bad",[ledger(2,extra)]),/Invalid contract deployments/);
});
