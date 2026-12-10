import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {ledgerDetailHref, parseLedgerDetail} from "../../web/ledger/ledger-reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "../../web/transaction/transaction-reference.mjs";
import {shareDownload, readDownload} from "../../web/downloads.mjs";
import {accountDetailHref, parseAccountDetail, accountRecord} from "../../web/account/account-reference.mjs";
import {contractDetailHref, parseContractDetail, contractRecord} from "../../web/contract/contract-reference.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const fixture = process.env.PERMANENT_URL_RECOVERY_FIXTURE;
const origin = "https://testnet-archive-web.vercel.app/";
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";

test("permanent record and download URLs survive migrated storage and reconstructed indexes", () => {
  // The Python integration test supplies real indexes reconstructed from pinned XDR.
  // Skip only when invoked independently by the general Node test glob.
  if (!fixture) return;
  const {reference, before, after} = JSON.parse(readFileSync(fixture, "utf8"));
  const {reset, other_reset: other, ledger, hash, key} = reference;
  const ledgerUrl = new URL(ledgerDetailHref(reset, ledger), origin);
  const transactionUrl = new URL(transactionDetailHref(reset, ledger, hash), origin);
  const accountUrl = new URL(accountDetailHref(reset, account), origin);
  const contractUrl = new URL(contractDetailHref(reset, contract), origin);
  const downloadUrl = new URL(shareDownload(origin, reset, key));
  const original = [ledgerUrl.href, transactionUrl.href, accountUrl.href,
    contractUrl.href, downloadUrl.href];

  for (const indexes of [before, after].map(rows => rows.map(validateIndex))) {
    assert.deepEqual(parseLedgerDetail(ledgerUrl.hash), {reset, sequence:ledger});
    assert.deepEqual(parseTransactionDetail(transactionUrl.hash), {reset, sequence:ledger, hash});
    assert.deepEqual(parseAccountDetail(accountUrl.hash), {reset, account});
    assert.deepEqual(parseContractDetail(contractUrl.hash), {reset, contract});
    assert.deepEqual([readDownload(downloadUrl.search).reset, readDownload(downloadUrl.search).key],
      [reset, key]);
    assert.equal(relatedRecord(indexes, reset, ledger).observations.length, 1);
    assert.equal(accountRecord(indexes, reset, account).observations.length, 0);
    assert.equal(contractRecord(indexes, reset, contract).observations.length, 0);
    assert.deepEqual(relatedRecord(indexes, reset, ledger, hash).observations[0].hashes, [hash]);
    assert.equal(relatedRecord(indexes, other, ledger).observations.length, 1);
    assert.equal(relatedRecord(indexes, other, ledger, hash).observations.length, 1);
    assert.equal(relatedRecord(indexes, reset, ledger, "cd".repeat(32)).observations.length, 0);
    // The same reset-relative key is not an excuse to switch historical scope.
    assert.equal(readDownload(downloadUrl.search.replace(reset, other)).reset, other);
  }
  // Rebuild the public URLs rather than reusing the same URL objects.
  assert.deepEqual([
    new URL(ledgerDetailHref(reset, ledger), origin).href,
    new URL(transactionDetailHref(reset, ledger, hash), origin).href,
    new URL(accountDetailHref(reset, account), origin).href,
    new URL(contractDetailHref(reset, contract), origin).href,
    new URL(shareDownload(origin, reset, key)).href
  ], original);
  assert.ok(original.every(url => !url.includes("migrated-provider") &&
    !url.includes("reconstructed-indexes") && !url.includes("X-Amz-")));
  assert.notEqual(ledgerDetailHref(other, ledger), ledgerDetailHref(reset, ledger));
});
