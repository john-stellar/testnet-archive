import assert from "node:assert/strict";
import test from "node:test";
import {ledgerDetailHref, parseLedgerDetail} from "../web/ledger-reference.mjs";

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
