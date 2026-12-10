import assert from "node:assert/strict";
import test from "node:test";
import {operationFilters, operationPage} from "../../web/operation/operation-listing.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const hash = "ab".repeat(32), reset = "2025-06-18";
const index = (source, types, accounts) => ({
  schema:"stellar-testnet-search-v1", reset_date:reset, source_uri:source,
  artifact_sha256:hash, ledgers:[{sequence:2, transaction_hashes:[hash],
    transaction_operations:{[hash]:types},
    ...(accounts === undefined ? {} : {transaction_operation_accounts:{[hash]:accounts}})}]
});

test("combined filters match per-operation accounts before pagination", () => {
  const indexes = [
    index("current", ["PAYMENT","CREATE_ACCOUNT","PAYMENT","PAYMENT"], [[account,muxed],[account],[],[account]]),
    index("legacy", ["PAYMENT"]),
    index("overlap", ["PAYMENT"], [[account,muxed]])
  ].map(validateIndex);
  const filters = operationFilters(" payment ", account);
  let cursor = null;
  const seen = [];
  do {
    const page = operationPage(indexes, cursor, 1, filters);
    seen.push(...page.rows.map(row => [row.source,row.operation]));
    cursor = page.nextCursor;
  } while (cursor);
  assert.deepEqual(seen,[["current",0],["current",3],["overlap",0]]);
  assert.deepEqual(operationPage(indexes,null,50,{account:muxed}).rows.map(row => row.source),
    ["current","overlap"]);
  assert.equal(operationPage(indexes,null,50,{type:"PAYMENT"}).rows.length,5);
  assert.equal(operationPage(indexes,null,50,{account}).rows.length,4);
  assert.equal(operationPage(indexes).rows.length,6);
  assert.deepEqual(operationPage(indexes,null,50,{type:"INFLATION"}),{rows:[],nextCursor:null});
});

test("invalid filter values and misaligned or noncanonical account vectors are rejected", () => {
  for (const value of ["not an account", "2", hash, "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"])
    assert.throws(() => operationFilters("",value), /valid Stellar G or M/);
  assert.throws(() => operationFilters("a b",""),/operation type/);
  for (const accounts of [null, [], [[account],[account]], [[account,account]], [["not a key"]]]) {
    assert.throws(() => validateIndex(index("bad",["PAYMENT"],accounts)),/Invalid operation accounts/);
  }
  const wrong = index("bad",["PAYMENT"],[[account]]);
  wrong.ledgers[0].transaction_operation_accounts = {["cd".repeat(32)]:[[account]]};
  assert.throws(() => validateIndex(wrong),/Invalid operation accounts/);
});
