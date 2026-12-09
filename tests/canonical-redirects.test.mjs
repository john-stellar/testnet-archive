import assert from "node:assert/strict";
import test from "node:test";
import {canonicalArchiveUrl, redirectCanonicalArchiveUrl} from "../web/canonical-redirects.mjs";

const root = "https://example.org/history/";
const reset = "2025-06-18";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const batch = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const address = page => root + page;

test("equivalent reset-scoped references redirect to one published form", () => {
  const cases = [
    ["ledger.html#ledger=002&reset=" + reset, "ledger.html#reset=" + reset + "&ledger=2"],
    ["transaction.html#hash=" + hash.toUpperCase() + "&ledger=02&reset=" + reset,
      "transaction.html#reset=" + reset + "&ledger=2&hash=" + hash],
    ["account.html#account=" + account + "&reset=" + reset,
      "account.html#reset=" + reset + "&account=" + account],
    ["contract.html#contract=" + contract + "&reset=" + reset,
      "contract.html#reset=" + reset + "&contract=" + contract],
    ["downloads.html?key=" + encodeURIComponent(batch) + "&reset=" + reset,
      "downloads.html?reset=" + reset + "&key=" + encodeURIComponent(batch)]
  ];
  for (const [input, expected] of cases) {
    assert.equal(canonicalArchiveUrl(address(input)), address(expected));
    assert.equal(canonicalArchiveUrl(address(expected)), null);
  }
});

test("ambiguous, malformed, and different-identity URLs never redirect", () => {
  const cases = [
    "ledger.html#reset=" + reset + "&ledger=2&ledger=3",
    "ledger.html#reset=" + reset + "&ledger=2&extra=1",
    "ledger.html?reset=" + reset + "#ledger=2",
    "ledger.html#reset=2025-02-30&ledger=2",
    "ledger.html#reset=" + reset + "&ledger=4294967296",
    "transaction.html#reset=" + reset + "&ledger=2&hash=" + hash.slice(1),
    "transaction.html#reset=" + reset + "&ledger=2&hash=" + hash + "&hash=" + hash,
    "account.html#reset=" + reset + "&account=" + contract,
    "contract.html#reset=" + reset + "&contract=" + account,
    "downloads.html?reset=" + reset + "&key=invalid",
    "downloads.html?reset=" + reset + "&key=" + encodeURIComponent(batch) + "&reset=2025-08-14",
    "downloads.html?reset=" + reset + "&key=%GG",
    "downloads.html?reset=" + reset + "&key=" + encodeURIComponent(batch) + "#other",
    "search.html?reset=" + reset,
    "index.html#main-content"
  ];
  for (const value of cases) assert.equal(canonicalArchiveUrl(address(value)), null, value);
});

test("canonical navigation replaces history without reloading or losing the selected document", () => {
  const current = {href:address("ledger.html#ledger=002&reset=" + reset)};
  const calls = [];
  const fakeHistory = {state:{loaded:true},replaceState:(...args) => calls.push(args)};
  assert.equal(redirectCanonicalArchiveUrl(current,fakeHistory),address("ledger.html#reset=" + reset + "&ledger=2"));
  assert.deepEqual(calls,[[fakeHistory.state,"",address("ledger.html#reset=" + reset + "&ledger=2")]]);
  assert.equal(redirectCanonicalArchiveUrl({href:calls[0][2]},fakeHistory),null);
  assert.equal(calls.length,1);
});
