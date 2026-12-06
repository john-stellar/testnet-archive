import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex,indexesForReset} from "../web/search.mjs";
import {contractAddress,contractActivityPage,contractReferenceStatus} from "../web/contract-activity.mjs";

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
