import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync, existsSync} from "node:fs";
import {ledgerDetailHref, parseLedgerDetail} from "../web/ledger-reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "../web/transaction-reference.mjs";
import {accountDetailHref, parseAccountDetail} from "../web/account-reference.mjs";
import {contractDetailHref, parseContractDetail} from "../web/contract-reference.mjs";
import {shareDownload, readDownload, retainedDownloadHref} from "../web/downloads.mjs";

const specification = readFileSync(new URL("../research/permanent-url-specification.md", import.meta.url), "utf8");
const origin = "https://testnet-archive-web.vercel.app/";
const reset = "2025-06-18", other = "2025-08-14";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";

test("published URL examples match the actual builders, parsers, and deployed pages", () => {
  const examples = [
    [ledgerDetailHref(reset, 2), parseLedgerDetail, {reset, sequence: 2}],
    [transactionDetailHref(reset, 2, hash.toUpperCase()), parseTransactionDetail, {reset, sequence: 2, hash}],
    [accountDetailHref(reset, account), parseAccountDetail, {reset, account}],
    [accountDetailHref(reset, muxed), parseAccountDetail, {reset, account: muxed}],
    [contractDetailHref(reset, contract), parseContractDetail, {reset, contract}]
  ];
  for (const [href, parse, expected] of examples) {
    assert.ok(specification.includes("`" + href + "`"), href);
    const url = new URL(href, origin);
    assert.equal(url.search, "");
    assert.ok(existsSync(new URL("../web" + url.pathname, import.meta.url)));
    assert.deepEqual(parse(url.hash), expected);
    assert.equal(parse(url.hash.replace(reset, other)).reset, other);
  }
  const download = new URL(shareDownload(origin, reset, key));
  assert.ok(specification.includes("`" + download.pathname.slice(1) + download.search + "`"));
  assert.equal(download.hash, "");
  assert.ok(existsSync(new URL("../web" + download.pathname, import.meta.url)));
  assert.equal(readDownload(download.search).key, key);
  assert.equal(readDownload(download.search.replace(reset, other)).reset, other);
});

test("permanent detail references cannot silently lose or duplicate their reset", () => {
  for (const [href, parse] of [
    [ledgerDetailHref(reset, 2), parseLedgerDetail],
    [transactionDetailHref(reset, 2, hash), parseTransactionDetail],
    [accountDetailHref(reset, account), parseAccountDetail],
    [contractDetailHref(reset, contract), parseContractDetail]
  ]) {
    const fragment = new URL(href, origin).hash;
    assert.throws(() => parse(fragment.replace("reset=" + reset + "&", "")));
    assert.throws(() => parse(fragment + "&reset=" + other));
  }
  const search = new URL(shareDownload(origin, reset, key)).search;
  assert.throws(() => readDownload(search.replace("reset=" + reset + "&", "")));
  assert.throws(() => readDownload(search + "&reset=" + other));
});


test("retained download links preserve exact reset-scoped identity without signing or origin change", () => {
  for (const date of [reset, other]) {
    const href = retainedDownloadHref(origin, date, key);
    const url = new URL(href);
    assert.equal(url.origin, origin.slice(0, -1));
    assert.equal(url.pathname, "/api/download");
    assert.equal(url.hash, "");
    assert.deepEqual([...url.searchParams], [["reset", date], ["key", key]]);
    assert.equal(readDownload(url.search).key, key);
  }
  assert.notEqual(retainedDownloadHref(origin, reset, key), retainedDownloadHref(origin, other, key));
  assert.throws(() => retainedDownloadHref(origin, reset, "../object"), /exact relative/);
  assert.ok(specification.includes("api/download?reset={reset}&key={encoded-key}"));
});
