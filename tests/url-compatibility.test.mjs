import assert from "node:assert/strict";
import {existsSync} from "node:fs";
import test from "node:test";
import {ledgerDetailHref, parseLedgerDetail} from "../web/ledger/ledger-reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "../web/transaction/transaction-reference.mjs";
import {accountDetailHref, parseAccountDetail} from "../web/account/account-reference.mjs";
import {contractDetailHref, parseContractDetail} from "../web/contract/contract-reference.mjs";
import {historicalDownload, shareDownload, readDownload} from "../web/downloads.mjs";

// These are independently pinned published URL shapes. Do not derive expected
// values from builders: changing both a builder and parser must still fail CI.
const origin = "https://testnet-archive-web.vercel.app/";
const reset = "2025-06-18";
const otherReset = "2025-08-14";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const canonical = [
  ["ledger.html#reset=2025-06-18&ledger=2",
    () => ledgerDetailHref(reset, 2), parseLedgerDetail, {reset, sequence:2}],
  ["transaction.html#reset=2025-06-18&ledger=2&hash=" + hash,
    () => transactionDetailHref(reset, 2, hash.toUpperCase()), parseTransactionDetail,
    {reset, sequence:2, hash}],
  ["account.html#reset=2025-06-18&account=" + account,
    () => accountDetailHref(reset, account), parseAccountDetail, {reset, account}],
  ["account.html#reset=2025-06-18&account=" + muxed,
    () => accountDetailHref(reset, muxed), parseAccountDetail, {reset, account:muxed}],
  ["contract.html#reset=2025-06-18&contract=" + contract,
    () => contractDetailHref(reset, contract), parseContractDetail, {reset, contract}]
];

test("pinned historical permalinks keep their paths, parameter order, and identity", () => {
  for (const [pinned, build, parse, identity] of canonical) {
    assert.equal(build(), pinned);
    const url = new URL(pinned, origin);
    assert.equal(url.search, "", pinned + " must keep fragment routing");
    assert.ok(existsSync(new URL("../web" + url.pathname, import.meta.url)), pinned);
    assert.deepEqual(parse(url.hash), identity);
    assert.deepEqual(parse(new URL(pinned.replace(reset, otherReset), origin).hash),
      {...identity, reset:otherReset});
    assert.equal(build().replace(reset, otherReset), pinned.replace(reset, otherReset));
  }
});

test("published download permalink retains exact encoded key without storage credentials", () => {
  const pinned = "https://testnet-archive-web.vercel.app/downloads.html" +
    "?reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst";
  assert.equal(shareDownload(origin, reset, key), pinned);
  const url = new URL(pinned);
  assert.equal(url.hash, "");
  assert.ok(existsSync(new URL("../web" + url.pathname, import.meta.url)));
  assert.deepEqual(readDownload(url.search), historicalDownload(reset, key));
  assert.equal(readDownload(url.search.replace(reset, otherReset)).reset, otherReset);
  assert.equal(readDownload(url.search).key, key);
  assert.ok(!/[?&](?:token|signature|expires|credential)=/i.test(pinned));
  assert.ok(!pinned.includes("aws-public-blockchain.s3.amazonaws.com"));
});

test("detail permalinks fail closed on missing, duplicate, reordered, or foreign fields", () => {
  for (const [pinned, , parse] of canonical) {
    const fragment = new URL(pinned, origin).hash;
    const fields = fragment.slice(1).split("&");
    const invalid = [
      "", "#" + fields.slice(1).join("&"),
      "#" + [...fields.slice(1), fields[0]].join("&"),
      fragment + "&reset=" + otherReset,
      fragment + "&" + fields.at(-1),
      fragment + "&signature=temporary",
      fragment + "%26source=mirror",
      fragment.replace(reset, "2025-02-30"),
      fragment.replace("reset=" + reset, "reset=" + otherReset).replace("&", "&reset=" + reset + "&"),
      fragment + "\n"
    ];
    for (const value of invalid) assert.throws(() => parse(value), value || "<empty>");
  }
});

test("download links reject ambiguous identities, forged object names, and credentials", () => {
  const search = new URL(shareDownload(origin, reset, key)).search;
  for (const invalid of [
    "", "?key=" + encodeURIComponent(key), search + "&reset=" + otherReset,
    search + "&key=" + encodeURIComponent(key),
    search + "&X-Amz-Signature=fake", search + "&token=fake",
    search.replace("reset=" + reset, "reset=2025-02-30"),
    search.replace("FFFFFFFD--2-3", "FFFFFFFC--2-3"),
    search.replace("FFFFFFFD--2-3", "FFFFFFFD--02-3"),
    search.replace("FFFFFFFF--0-63", "FFFFFFFE--0-63")
  ]) {
    if (invalid === "") assert.equal(readDownload(invalid), null);
    else assert.throws(() => readDownload(invalid), invalid);
  }
});

test("ledger and transaction bounds and hash normalization are stable", () => {
  assert.equal(ledgerDetailHref(reset, 4294967295),
    "ledger.html#reset=2025-06-18&ledger=4294967295");
  assert.equal(parseLedgerDetail("#reset=2025-06-18&ledger=4294967295").sequence, 4294967295);
  for (const sequence of [1, 4294967296, 2.5, "2", null]) {
    assert.throws(() => ledgerDetailHref(reset, sequence));
  }
  assert.equal(parseTransactionDetail(
    "#reset=2025-06-18&ledger=2&hash=" + hash.toUpperCase()).hash, hash);
  for (const invalid of ["00", "g".repeat(64), hash + "0", ""]) {
    assert.throws(() => transactionDetailHref(reset, 2, invalid));
  }
});

test("permalink targets must not silently resolve a different reset", () => {
  for (const [pinned, , parse, identity] of canonical) {
    const original = parse(new URL(pinned, origin).hash);
    const alternative = parse(new URL(pinned.replace(reset, otherReset), origin).hash);
    assert.equal(original.reset, reset);
    assert.equal(alternative.reset, otherReset);
    assert.notDeepEqual(alternative, identity);
  }
  const original = readDownload(new URL(shareDownload(origin, reset, key)).search);
  const alternative = readDownload(new URL(shareDownload(origin, otherReset, key)).search);
  assert.equal(original.key, alternative.key);
  assert.notEqual(original.reset, alternative.reset);
});
