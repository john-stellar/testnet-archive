import assert from "node:assert/strict";
import test from "node:test";
import {publicRecordId, parsePublicRecordId} from "../../web/public-api-identifiers.mjs";
import {ledgerDetailHref} from "../../web/ledger/ledger-reference.mjs";
import {transactionDetailHref} from "../../web/transaction/transaction-reference.mjs";
import {operationDetailHref} from "../../web/operation/operation-reference.mjs";
import {accountDetailHref} from "../../web/account/account-reference.mjs";
import {contractDetailHref} from "../../web/contract/contract-reference.mjs";
import {assetDetailHref} from "../../web/asset/asset-reference.mjs";
import {shareDownload} from "../../web/downloads.mjs";

const reset = "2025-06-18", hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const records = [
  ["ledger", {reset, sequence:2}, ledgerDetailHref(reset, 2)],
  ["transaction", {reset, sequence:2, hash}, transactionDetailHref(reset, 2, hash)],
  ["operation", {reset, sequence:2, hash, position:0, operation:1},
    operationDetailHref(reset, 2, hash, 0, 1)],
  ["account", {reset, account}, accountDetailHref(reset, account)],
  ["contract", {reset, contract}, contractDetailHref(reset, contract)],
  ["asset", {reset, type:"native", code:"", issuer:"", id:""},
    assetDetailHref({reset, type:"native"})],
  ["source-object", {reset, key},
    new URL(shareDownload("https://example.org/", reset, key)).pathname.slice(1) +
      new URL(shareDownload("https://example.org/", reset, key)).search]
];

test("API identifiers are exactly the website's canonical, origin-free record IDs", () => {
  for (const [kind, reference, href] of records) {
    const id = publicRecordId(kind, reference);
    assert.equal(id, href, kind);
    assert.deepEqual(parsePublicRecordId(kind, id),
      kind === "asset" ? {reset, type:"native", code:"", issuer:"", id:""} : reference);
    assert.ok(!id.includes("https://") && !id.includes("scan_id="));
  }
});

test("identical values under different resets have distinct API identities", () => {
  for (const [kind, reference] of records) {
    const id = publicRecordId(kind, reference);
    const changed = publicRecordId(kind, {...reference, reset:"2025-08-14"});
    assert.notEqual(id, changed, kind);
  }
  assert.notEqual(publicRecordId("operation", records[2][1]),
    publicRecordId("operation", {...records[2][1], position:1}));
  assert.notEqual(publicRecordId("asset", records[5][1]),
    publicRecordId("asset", {reset, type:"credit", code:"XLM", issuer:account}));
});

test("API identifiers reject aliases, injection, and wrong record kinds", () => {
  for (const [kind, , href] of records) {
    for (const invalid of [href + "&reset=2025-08-14", href + "\n",
      href.replace(reset, "2025-02-30"), "https://example.org/" + href,
      href.replace(reset, "2025-08-14") + "#extra"]) {
      assert.throws(() => parsePublicRecordId(kind, invalid), invalid);
    }
    assert.throws(() => parsePublicRecordId("unknown", href));
  }
  assert.throws(() => parsePublicRecordId("ledger", records[1][2]));
  assert.throws(() => parsePublicRecordId("source-object",
    records[6][2].replace("%2F", "/")));
  assert.throws(() => publicRecordId("transaction", {reset, hash}));
  assert.throws(() => publicRecordId("source-object", {reset, key:"signed-url"}));
});
