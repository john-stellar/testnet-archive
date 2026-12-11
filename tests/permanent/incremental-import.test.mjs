import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {ledgerDetailHref, parseLedgerDetail} from "../../web/ledger/reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "../../web/transaction/reference.mjs";
import {shareDownload, readDownload} from "../../web/downloads.mjs";
import {relatedRecord} from "../../web/record/navigation.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const fixture = process.env.INCREMENTAL_IMPORT_URL_FIXTURE;
const origin = "https://testnet-archive-web.vercel.app/";

test("published permalinks retain their original observations after additional imports",
  {skip: !fixture}, () => {
    const {reset, other, hash, key, new_key, before, after} = JSON.parse(readFileSync(fixture, "utf8"));
    const initial = before.map(validateIndex);
    const expanded = after.map(validateIndex);
    const ledger = new URL(ledgerDetailHref(reset, 3), origin);
    const transaction = new URL(transactionDetailHref(reset, 3, hash), origin);
    const download = new URL(shareDownload(origin, reset, key));
    const published = [ledger.href, transaction.href, download.href];

    const ledgerIdentity = parseLedgerDetail(ledger.hash);
    const transactionIdentity = parseTransactionDetail(transaction.hash);
    assert.deepEqual(ledgerIdentity, {reset, sequence: 3});
    assert.deepEqual(transactionIdentity, {reset, sequence: 3, hash});
    const observations = (indexes, reference) =>
      relatedRecord(indexes, reference.reset, reference.sequence, reference.hash ?? null).observations;
    for (const reference of [ledgerIdentity, transactionIdentity]) {
      const original = observations(initial, reference);
      assert.equal(original.length, 1);
      assert.deepEqual(observations(expanded, reference), original);
    }
    assert.deepEqual([readDownload(download.search).reset, readDownload(download.search).key],
      [reset, key]);
    assert.equal(relatedRecord(initial, reset, 4).observations.length, 0);
    assert.equal(relatedRecord(expanded, reset, 4).observations.length, 1);
    assert.equal(relatedRecord(initial, other, 3, hash).observations.length, 0);
    const otherObservation = relatedRecord(expanded, other, 3, hash).observations;
    assert.equal(otherObservation.length, 1);
    assert.notEqual(otherObservation[0].source, observations(initial, transactionIdentity)[0].source);
    assert.notEqual(transactionDetailHref(other, 3, hash), transactionDetailHref(reset, 3, hash));
    assert.notEqual(shareDownload(origin, reset, new_key), download.href);
    assert.deepEqual([
      new URL(ledgerDetailHref(reset, 3), origin).href,
      new URL(transactionDetailHref(reset, 3, hash), origin).href,
      new URL(shareDownload(origin, reset, key)).href,
    ], published);
  });
