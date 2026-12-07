import assert from "node:assert/strict";
import test from "node:test";
import {ledgerPage} from "../web/ledger-listing.mjs";

function fixture(reset,first,last,source){return {reset_date:reset,source_uri:source,artifact_sha256:"a".repeat(64),ledgers:Array.from({length:last-first+1},(_,i)=>({sequence:first+i,transaction_hashes:[]}))}}

test("keyset pages traverse resets, gaps, and overlapping observations without loss", () => {
  const indexes = [fixture("2025-06-18", 2, 4, "a"),
    fixture("2025-12-18", 2, 3, "b"), fixture("2025-06-18", 3, 5, "c"),
    fixture("2025-06-18", 10, 10, "d")];
  const expected = [["2025-12-18",3,"b"],["2025-12-18",2,"b"],["2025-06-18",10,"d"],["2025-06-18",5,"c"],["2025-06-18",4,"a"],["2025-06-18",4,"c"],["2025-06-18",3,"a"],["2025-06-18",3,"c"],["2025-06-18",2,"a"]];
  for (const limit of [1, 2, 3, 9, 50]) {
    const seen = [];
    let cursor = null;
    do {
      const page = ledgerPage(indexes, cursor, limit);
      assert.ok(page.rows.length <= limit);
      seen.push(...page.rows.map(row => [row.reset, row.sequence, row.source]));
      cursor = page.nextCursor;
    } while (cursor);
    assert.deepEqual(seen, expected);
  }
});

test("empty and exact final pages have no continuation", () => {
  assert.deepEqual(ledgerPage([]), {rows: [], nextCursor: null});
  const indexes = [fixture("2025-06-18", 2, 101, "batch")];
  const first = ledgerPage(indexes);
  assert.equal(first.rows.length, 50);
  assert.equal(first.rows[0].sequence, 101);
  const last = ledgerPage(indexes, first.nextCursor);
  assert.equal(last.rows.length, 50);
  assert.equal(last.rows.at(-1).sequence, 2);
  assert.equal(last.nextCursor, null);
  assert.deepEqual(ledgerPage(indexes), first);
  for (const limit of [0, 101, 1.5, "50"]) assert.throws(() => ledgerPage(indexes, null, limit));
});

test("filtered pages skip excluded observations without losing matching lookahead", () => {
  const indexes = [fixture("2025-06-18", 2, 8, "a")];
  const matches = ledger => ledger.sequence % 2 === 0;
  const first = ledgerPage(indexes, null, 2, matches);
  assert.deepEqual(first.rows.map(row => row.sequence), [8, 6]);
  const second = ledgerPage(indexes, first.nextCursor, 2, matches);
  assert.deepEqual(second.rows.map(row => row.sequence), [4, 2]);
  assert.equal(second.nextCursor, null);
});
