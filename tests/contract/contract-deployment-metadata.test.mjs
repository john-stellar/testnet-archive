import test from "node:test";
import assert from "node:assert/strict";
import {contractCreationActivity, validateContractDeployments} from "../../web/contract/contract-deployments.mjs";

const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const hash = "ab".repeat(32), codeHash = "cd".repeat(32);
const base = {address,operation_index:1,change_index:2};
const wasm = {executable_type:"CONTRACT_EXECUTABLE_WASM",wasm_sha256:codeHash,last_modified_ledger:9};
const sac = {executable_type:"CONTRACT_EXECUTABLE_STELLAR_ASSET",wasm_sha256:null,last_modified_ledger:9};
const ledger = row => ({contract_addresses:[address],transaction_hashes:[hash],
  transaction_results:{[hash]:{code:0}},transaction_contract_deployments:{[hash]:[row]}});
const validate = row => validateContractDeployments(ledger(row),value=>value===address);

test("recorded nested deployments display the actual executable or explicit legacy absence",()=>{
  for (const row of [base,{...base,metadata:wasm},{...base,metadata:sac}]) validate(row);
  assert.match(contractCreationActivity(ledger({...base,metadata:wasm}),hash,address)[0],
    new RegExp("Recorded Wasm SHA-256: "+codeHash+" · Instance last-modified ledger: 9"));
  assert.match(contractCreationActivity(ledger({...base,metadata:sac}),hash,address)[0],
    /Recorded Stellar Asset Contract \(no Wasm hash\)/);
  assert.match(contractCreationActivity(ledger(base),hash,address)[0],/metadata unavailable/);
  assert.deepEqual(contractCreationActivity(ledger({...base,metadata:wasm}),hash,"other"),[]);
});

test("malformed or contradictory executable metadata is rejected",()=>{
  for (const metadata of [null,{}, {...wasm,wasm_sha256:null},{...wasm,wasm_sha256:"ab"},
    {...wasm,wasm_sha256:codeHash.toUpperCase()},{...sac,wasm_sha256:codeHash},
    {...wasm,last_modified_ledger:-1},{...wasm,last_modified_ledger:2**32},
    {...wasm,executable_type:"unknown"},{...wasm,extra:true}]) {
    assert.throws(()=>validate({...base,metadata}),/Invalid contract deployments/);
  }
});

test("submitted metadata remains distinct from recorded instance executable",()=>{
  const record = ledger({...base,metadata:wasm});
  record.transaction_operation_host_functions = {[hash]:[{
    kind:"HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2",derived_contract:address,
    wasm_sha256:hash,source:"source",deployer_xdr:"deployer",salt:hash,
    constructor_argument_count:2}]};
  const lines = contractCreationActivity(record,hash,address);
  assert.match(lines[0],/Submitted.*Application outcome unavailable.*Submitted source: source.*Deployer address XDR: deployer.*Constructor arguments: 2/);
  assert.ok(lines[0].includes(hash));
  assert.ok(lines[1].includes(codeHash));
});
