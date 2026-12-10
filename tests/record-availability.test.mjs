import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {readCoverage} from "../web/hosted-coverage.mjs";
import {lookupAvailability, lookupAvailabilityMessage, indexedLedgerPresent} from "../web/record/record-availability.mjs";

const reset = "2026-08-14", other = "2026-05-01";
const known = {state:"ready", value:readCoverage(JSON.stringify({
  schema:"stellar-testnet-archive-coverage-v1",
  resets:[{reset_date:reset, ranges:[[2,4],[8,10]]}]
}))};

test("published coverage separates unimported gaps and tails from imported unresolved ledgers", () => {
  for (const sequence of [5,7,11,4294967295]) {
    assert.equal(lookupAvailability(known,reset,sequence),"not-imported");
  }
  assert.equal(lookupAvailability(known,other,2),"not-imported");
  assert.equal(lookupAvailability({state:"empty",value:[]},reset,2),"not-imported");
  for (const sequence of [2,4,8,10]) {
    assert.equal(lookupAvailability(known,reset,sequence),"unresolved");
  }
  assert.equal(lookupAvailability(known,reset,4,{found:true}),"found");
});

test("absence needs examined ledger evidence; missing or stale snapshots remain qualified", () => {
  const indexes = [
    {reset_date:reset,ledgers:[{sequence:8,transaction_hashes:["ab".repeat(32)]}]},
    {reset_date:other,ledgers:[{sequence:8,transaction_hashes:[]}]}
  ];
  assert.equal(indexedLedgerPresent(indexes,reset,8),true);
  assert.equal(indexedLedgerPresent(indexes,reset,9),false);
  assert.equal(indexedLedgerPresent(indexes,other,8),true);
  assert.equal(lookupAvailability(known,reset,8,{assessed:true}),"absent");
  assert.equal(lookupAvailability(known,reset,9,{assessed:false}),"unresolved");
  assert.equal(lookupAvailability(known,reset,7,{assessed:true}),"absent-selected");
  assert.equal(lookupAvailability({state:"unavailable"},reset,8,{assessed:true}),"absent-selected");
  assert.equal(lookupAvailability({state:"error"},reset,8),"unknown");
  assert.equal(lookupAvailability({state:"loading"},reset,8),"unknown");
  assert.equal(lookupAvailability({state:"ready",value:[]},reset,8,{found:true}),"found");
  assert.match(lookupAvailabilityMessage("absent","Transaction"),/selected indexed ledger/);
  assert.match(lookupAvailabilityMessage("absent","Transaction"),/does not establish absence/);
  assert.match(lookupAvailabilityMessage("not-imported","Ledger"),/published imported coverage/);
  assert.match(lookupAvailabilityMessage("unknown","Ledger"),/cannot be classified/);
  for (const invalid of [0,1,4294967296,2.5,"2"]) {
    assert.throws(() => lookupAvailability(known,reset,invalid));
  }
  assert.throws(() => lookupAvailability(known,"2026-02-30",2));
});

test("permanent ledger and transaction detail routes use coverage-aware lookup messages", () => {
  for (const page of ["ledger/ledger-detail-page.mjs","transaction/transaction-detail-page.mjs"]) {
    const source = readFileSync(new URL("../web/" + page, import.meta.url),"utf8");
    assert.match(source,/showCoverage\(result =>/);
    assert.match(source,/lookupAvailability\(importedCoverage, reset, sequence/);
    assert.match(source,/lookupAvailabilityMessage\(state,/);
  }
  const transaction = readFileSync(new URL("../web/transaction/transaction-detail-page.mjs",import.meta.url),"utf8");
  assert.match(transaction,/assessed: indexedLedgerPresent\(indexes, reset, sequence\)/);
  const navigation = readFileSync(new URL("../web/record/record-navigation.mjs",import.meta.url),"utf8");
  assert.match(navigation,/indexedLedgerPresent\(getIndexes\(\) \?\? \[\], reset, sequence\)/);
});
