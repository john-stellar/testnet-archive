import assert from "node:assert/strict";
import test from "node:test";
import {transactionPage} from "../../web/transaction/transaction-listing.mjs";

const a = "ab".repeat(32), b = "cd".repeat(32);
function fixture(reset, source, first, ledgers) {
  return {reset_date: reset, source_uri: source, artifact_sha256: "ef".repeat(32),
    ledgers: ledgers.map((transaction_hashes, i) => ({sequence: first + i, transaction_hashes}))};
}

test("transaction pages preserve source and reset identity, including overlapping observations", () => {
  const indexes = [
    fixture("2025-06-18", "a", 2, [[a], [], [b, a.toUpperCase()]]),
    fixture("2025-12-18", "b", 2, [[a, b]]),
    fixture("2025-06-18", "c", 4, [[a], []])
  ];
  const expected = [
    ["2025-12-18", 2, "b", a], ["2025-12-18", 2, "b", b],
    ["2025-06-18", 4, "a", b], ["2025-06-18", 4, "a", a],
    ["2025-06-18", 4, "c", a], ["2025-06-18", 2, "a", a]
  ];
  for (const filter of ["", a.toUpperCase(), b, "00".repeat(32)]) {
    for (const limit of [1, 2, 3, 6, 50]) {
      const seen = [];
      let cursor = null;
      do {
        const page = transactionPage(indexes, filter, cursor, limit);
        assert.deepEqual(transactionPage(indexes, filter, cursor, limit), page);
        assert.ok(page.rows.length <= limit);
        seen.push(...page.rows.map(row => [row.reset, row.sequence, row.source, row.hash]));
        cursor = page.nextCursor;
      } while (cursor);
      assert.deepEqual(seen, expected.filter(row => !filter || row[3] === filter.toLowerCase()));
    }
  }
});

test("empty ledgers, exact page boundaries, and invalid filters", () => {
  assert.deepEqual(transactionPage([]), {rows: [], nextCursor: null});
  assert.deepEqual(transactionPage([fixture("2025-06-18", "a", 2, [[]])]),
    {rows: [], nextCursor: null});
  const index = fixture("2025-06-18", "a", 2, [Array(100).fill(a)]);
  const first = transactionPage([index]);
  assert.equal(first.rows.length, 50);
  assert.equal(first.rows[0].transactions, 100);
  assert.equal(first.rows[0].verification, "Not checked — index only");
  const last = transactionPage([index], "", first.nextCursor);
  assert.equal(last.rows.length, 50);
  assert.equal(last.nextCursor, null);
  assert.throws(() => transactionPage([index], "bad"));
  for (const limit of [0, 101, 1.5]) assert.throws(() => transactionPage([index], "", null, limit));
});
