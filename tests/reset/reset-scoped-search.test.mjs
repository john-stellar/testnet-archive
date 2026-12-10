import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {indexesForReset, searchIndexes, matchingResets, validateIndex} from "../../web/search/search.mjs";

const old = "2025-06-18", next = "2025-08-14", unknown = "2025-12-18";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const batch = (reset, sequence, hashes, accounts) => validateIndex({
  schema: "stellar-testnet-search-v1", reset_date: reset,
  artifact_sha256: "ef".repeat(32), source_uri: reset + "/" + sequence,
  ledgers: [{sequence, transaction_hashes: hashes, account_addresses: accounts}]
});
const indexes = [
  batch(old, 2, [hash], [account]),
  batch(old, 5, [], [account]),
  batch(next, 2, [hash.toUpperCase()], [account]),
  batch(next, 7, [hash], [])
];
const identities = rows => rows.map(row => [row.reset, row.sequence]);

test("identical hashes in separate resets never collapse or leak into scoped results", () => {
  assert.deepEqual(identities(searchIndexes(indexes, hash)), [[old, 2], [next, 2], [next, 7]]);
  assert.deepEqual(identities(searchIndexes(indexes, hash.toUpperCase(), old)), [[old, 2]]);
  assert.deepEqual(identities(searchIndexes(indexes, hash, next)), [[next, 2], [next, 7]]);
  assert.deepEqual(searchIndexes(indexes, hash, unknown), []);
});

test("account history remains within the selected reset, including repeated sequences", () => {
  assert.deepEqual(identities(searchIndexes(indexes, account, old)), [[old, 2], [old, 5]]);
  assert.deepEqual(identities(searchIndexes(indexes, account, next)), [[next, 2]]);
  assert.deepEqual(identities(searchIndexes(indexes, account)), [[old, 2], [old, 5], [next, 2]]);
  assert.deepEqual(searchIndexes(indexes, account, unknown), []);
  assert.deepEqual(indexesForReset(indexes, unknown), []);
  for (const reset of ["2025-02-30", "2025", null, "0000-01-01"]) {
    assert.throws(() => searchIndexes(indexes, account, reset), /valid reset date/);
  }
});

test("the transaction and general search forms expose a labeled optional reset filter", () => {
  for (const page of ["search", "transactions"]) {
    const html = readFileSync(new URL("../../web/" + page + ".html", import.meta.url), "utf8");
    assert.match(html, /<label for="search-reset">Reset date \(optional\)<\/label>/);
    assert.match(html, /<input id="search-reset" type="date"/);
  }
});

test("unqualified identifiers list every matching reset without hiding repeated observations", () => {
  const shared = batch(old, 2, [hash], [account]);
  const selected = [indexes[2], indexes[3], shared, indexes[1], shared];
  const matches = searchIndexes(selected, hash);
  assert.deepEqual(identities(matches), [[old, 2], [old, 2], [next, 2], [next, 7]]);
  assert.deepEqual(matchingResets(matches), [
    {reset: old, observations: 2, ledgerCount: 1},
    {reset: next, observations: 2, ledgerCount: 2}
  ]);
  assert.deepEqual(matchingResets(searchIndexes(selected, hash, old)),
    [{reset: old, observations: 2, ledgerCount: 1}]);
  assert.deepEqual(matchingResets(searchIndexes(selected, hash, unknown)), []);
  assert.deepEqual(matchingResets(searchIndexes(selected, account)).map(group => group.reset),
    [old, next]);
});

test("unqualified search page presents matching resets without claiming complete archive coverage", () => {
  const html = readFileSync(new URL("../../web/search.html", import.meta.url), "utf8");
  assert.match(html, /id="matching-resets" aria-labelledby="matching-resets-heading" hidden/);
  assert.match(html, /id="matching-reset-rows"/);
  assert.match(html, /Matching resets in selected local indexes/);
  const script = readFileSync(new URL("../../web/search/search-page.mjs", import.meta.url), "utf8");
  assert.match(script, /renderMatches\(matches, !scope && !filtered\)/);
  assert.match(script, /resetSummary.hidden = !groups.length/);
});
