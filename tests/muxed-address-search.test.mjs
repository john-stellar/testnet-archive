import test from "node:test";
import assert from "node:assert/strict";
import {parseQuery, validateIndex, searchIndexes} from "../web/search/search.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const zero = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const one = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAFNZG";
const max = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB7777777777776NSK";
const reset = "2026-08-14", other = "2026-11-13";
const index = (date, ledger) => validateIndex({
  schema: "stellar-testnet-search-v1", reset_date: date,
  artifact_sha256: "ab".repeat(32), source_uri: "example/" + date,
  ledgers: [{sequence: 2, transaction_hashes: [], ...ledger}]
});

test("muxed addresses retain exact uint64 IDs and separate classic and contract identities", () => {
  for (const address of [account, contract, zero, one, max]) {
    assert.deepEqual(parseQuery(address), {address});
  }
  const indexes = [
    index(reset, {account_addresses: [account], muxed_account_addresses: [zero, max]}),
    index(other, {account_addresses: [account], muxed_account_addresses: [one], contract_addresses: [contract]})
  ];
  const dates = address => searchIndexes(indexes, address).map(row => row.reset);
  assert.deepEqual(dates(account), [reset, other]);
  assert.deepEqual(dates(zero), [reset]);
  assert.deepEqual(dates(max), [reset]);
  assert.deepEqual(dates(one), [other]);
  assert.deepEqual(dates(contract), [other]);
  assert.deepEqual(searchIndexes(indexes, one, reset), []);
  assert.deepEqual(searchIndexes([index(reset, {account_addresses: [account]})], zero), []);
});

test("wrong address kinds, checksums, and noncanonical padding are rejected", () => {
  for (const invalid of [zero.slice(0, -1) + "A", zero.slice(0, -1) + "H", zero.slice(1)]) {
    assert.throws(() => parseQuery(invalid), /Enter a ledger/);
  }
  assert.throws(() => index(reset, {account_addresses: [zero]}), /Invalid address/);
  assert.throws(() => index(reset, {muxed_account_addresses: [account]}), /Invalid address/);
  assert.throws(() => index(reset, {contract_addresses: [zero]}), /Invalid address/);
});
