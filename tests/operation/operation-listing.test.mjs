import assert from "node:assert/strict";
import test from "node:test";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const older = "2025-06-18", newer = "2025-08-14";
const a = "ab".repeat(32), b = "cd".repeat(32), c = "ef".repeat(32);
const ledger = (sequence, hashes, vectors) => ({sequence, transaction_hashes:hashes,
  ...(vectors === undefined ? {} : {transaction_operations:vectors})});
const batch = (reset, source, ledgers) => validateIndex({schema:"stellar-testnet-search-v1",
  reset_date:reset, source_uri:source, artifact_sha256:c, ledgers});

test("operation cursors preserve reset, ledger, source, transaction, and operation order", () => {
  const indexes = [
    batch(older,"first",[ledger(2,[a],{[a]:["INFLATION"]}),ledger(3,[a,b],{[a]:["PAYMENT","CREATE_ACCOUNT","PAYMENT"],[b]:["BUMP_SEQUENCE"]})]),
    batch(newer,"new",[ledger(2,[a.toUpperCase()],{[a]:["PAYMENT"]})]),
    batch(older,"overlap",[ledger(3,[a],{[a]:["SET_OPTIONS","PAYMENT"]}),ledger(4,[a,b,b],{[a]:[]})]),
    batch(older,"legacy",[ledger(10,[a])])
  ];
  const expected = [
    [newer,2,"new",0,0,"PAYMENT"],[older,3,"first",0,0,"PAYMENT"],
    [older,3,"first",0,1,"CREATE_ACCOUNT"],[older,3,"first",0,2,"PAYMENT"],
    [older,3,"first",1,0,"BUMP_SEQUENCE"],[older,3,"overlap",0,0,"SET_OPTIONS"],
    [older,3,"overlap",0,1,"PAYMENT"],[older,2,"first",0,0,"INFLATION"]
  ];
  for (const limit of [1,2,3,4,8,50,100]) {
    let cursor = null;
    const seen = [];
    do {
      const page = operationPage(indexes,cursor,limit);
      assert.ok(page.rows.length <= limit);
      assert.ok(page.rows.every(row => row.digest === c));
      seen.push(...page.rows.map(row => [row.reset,row.sequence,row.source,row.position,row.operation,row.type]));
      cursor = page.nextCursor;
    } while (cursor);
    assert.deepEqual(seen,expected);
  }
});

test("exact page endings, empty indexes, and invalid limits", () => {
  assert.deepEqual(operationPage([]),{rows:[],nextCursor:null});
  const indexes = [batch(older,"batch",[ledger(2,[a],{[a]:Array(100).fill("PAYMENT")})])];
  const first = operationPage(indexes), second = operationPage(indexes,first.nextCursor);
  assert.equal(first.rows.length,50);
  assert.equal(second.rows.length,50);
  assert.equal(second.rows[0].operation,50);
  assert.equal(second.rows.at(-1).operation,99);
  assert.equal(second.nextCursor,null);
  assert.deepEqual(operationPage(indexes),first);
  for (const size of [0,101,1.5,"50"]) assert.throws(() => operationPage(indexes,null,size));
});
