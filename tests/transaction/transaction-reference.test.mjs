import assert from "node:assert/strict";
import test from "node:test";
import {transactionDetailHref, parseTransactionDetail} from "../../web/transaction/transaction-reference.mjs";

const hash = "ab".repeat(32);
test("transaction references retain reset, ledger, and normalized hash", () => {
  for (const [reset, sequence] of [["2024-02-29", 2], ["2025-12-18", 4294967295]]) {
    const href = transactionDetailHref(reset, sequence, hash.toUpperCase());
    assert.equal(href, "transaction.html#reset=" + reset + "&ledger=" + sequence + "&hash=" + hash);
    assert.deepEqual(parseTransactionDetail(href.slice(href.indexOf("#"))), {reset, sequence, hash});
  }
});

test("invalid and ambiguous transaction references are rejected", () => {
  const fragment = "#reset=2025-06-18&ledger=2&hash=" + hash;
  for (const invalid of ["", "#hash=" + hash, fragment + "\n", fragment + "&hash=" + hash,
    fragment.replace("2025-06-18", "2025-02-30"), fragment.replace("ledger=2", "ledger=1"),
    fragment.replace("ledger=2", "ledger=4294967296"), fragment.slice(0,-1), fragment + "g"]) {
    assert.throws(() => parseTransactionDetail(invalid));
  }
  assert.throws(() => transactionDetailHref("2025-06-18", 2, hash + "\n"));
  assert.throws(() => transactionDetailHref("2025-06-18", 2, null));
});
