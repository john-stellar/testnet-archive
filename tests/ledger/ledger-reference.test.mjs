import assert from "node:assert/strict";
import test from "node:test";
import {ledgerDetailHref, parseLedgerDetail, resolveLedgerReference} from "../../web/ledger/ledger-reference.mjs";

test("ledger detail references retain the full reset-qualified identity", () => {
  for (const [reset, sequence] of [["2024-02-29", 2], ["2025-12-18", 4294967295]]) {
    const href = ledgerDetailHref(reset, sequence);
    assert.equal(href, "ledger.html#reset=" + reset + "&ledger=" + sequence);
    assert.deepEqual(parseLedgerDetail(href.slice(href.indexOf("#"))), {reset, sequence});
  }
});

test("malformed and ambiguous ledger detail references fail closed", () => {
  for (const fragment of ["", "#ledger=2", "#reset=2025-02-30&ledger=2",
    "#reset=2025-06-18&ledger=1", "#reset=2025-06-18&ledger=4294967296",
    "#reset=2025-06-18&ledger=02", "#reset=2025-06-18&ledger=2&ledger=3",
    "#reset=2025-06-18&ledger=2&url=https://example.com", "#reset=2025-06-18&ledger=2%0a", "#reset=2025-06-18&ledger=2\n"]) {
    assert.throws(() => parseLedgerDetail(fragment));
  }
  assert.throws(() => ledgerDetailHref("2025-06-18", "2"));
});

test("a sequence does not silently choose among Testnet resets", () => {
  const indexes = [
    {reset_date: "2025-08-14", ledgers: [{sequence: 2}, {sequence: 3}]},
    {reset_date: "2025-06-18", ledgers: [{sequence: 2}]},
    {reset_date: "2025-06-18", ledgers: [{sequence: 2}]}
  ];
  assert.deepEqual(resolveLedgerReference(indexes, 2), {
    status: "ambiguous", candidates: ["2025-06-18", "2025-08-14"]
  });
  assert.deepEqual(resolveLedgerReference(indexes, 2, "2025-06-18"), {
    status: "resolved", reset: "2025-06-18", sequence: 2,
    href: "ledger.html#reset=2025-06-18&ledger=2"
  });
  assert.deepEqual(resolveLedgerReference(indexes, 3), {
    status: "resolved", reset: "2025-08-14", sequence: 3,
    href: "ledger.html#reset=2025-08-14&ledger=3"
  });
  assert.deepEqual(resolveLedgerReference(indexes, 4), {status: "unavailable", candidates: []});
  assert.deepEqual(resolveLedgerReference(indexes, 2, "2025-12-18"),
    {status: "unavailable", candidates: []});
  for (const [sequence, reset] of [[1, ""], [4294967296, ""], [2, "2025-02-30"], [2, null], ["2", ""]]) {
    assert.throws(() => resolveLedgerReference(indexes, sequence, reset), /Invalid reset-qualified/);
  }
  assert.throws(() => parseLedgerDetail("#ledger=2"));
});
