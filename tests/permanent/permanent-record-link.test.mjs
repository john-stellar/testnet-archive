import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {permanentRecordUrl, appendPermanentRecordLink} from "../../web/permanent-record-link.mjs";
import {ledgerDetailHref} from "../../web/ledger/ledger-reference.mjs";
import {transactionDetailHref} from "../../web/transaction/transaction-reference.mjs";
import {accountDetailHref} from "../../web/account/account-reference.mjs";
import {contractDetailHref} from "../../web/contract/contract-reference.mjs";
import {assetDetailHref} from "../../web/asset/asset-reference.mjs";
import {operationDetailHref} from "../../web/operation/operation-reference.mjs";

const origin = "https://archive.example.test/explorer/";
const reset = "2025-06-18";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";

function documentStub() {
  const createElement = tag => ({
    tag, children: [], textContent: "", hidden: false, attributes: {},
    append(...items) { this.children.push(...items); },
    setAttribute(key, value) { this.attributes[key] = value; },
    addEventListener(type, listener) { this.listeners ??= {}; this.listeners[type] = listener; },
    click() { return this.listeners.click(); }
  });
  return {createElement};
}

test("canonical copied record URLs retain reset scope and omit navigation state", () => {
  const examples = [
    ledgerDetailHref(reset, 2),
    transactionDetailHref(reset, 2, hash),
    accountDetailHref(reset, account),
    contractDetailHref(reset, contract),
    assetDetailHref({reset, type:"native", code:"", issuer:"", id:""}),
    operationDetailHref(reset, 2, hash, 0, 1)
  ];
  for (const href of examples) {
    const url = permanentRecordUrl(origin + "search.html?cursor=temporary#query=ledger", href);
    assert.equal(url, new URL(href, origin).href);
    assert.ok(url.includes("reset=" + reset));
    assert.ok(!url.includes("cursor="));
  }
  assert.throws(() => permanentRecordUrl(origin, "https://another.example/ledger.html#reset=" + reset));
});

test("copy controls provide the canonical URL and accessible failure feedback", async () => {
  const doc = documentStub(), host = doc.createElement("div");
  const copied = [];
  const controls = appendPermanentRecordLink(host, ledgerDetailHref(reset, 2), {
    doc, page:origin + "search.html?index=private#temporary",
    copy:async value => { copied.push(value); }
  });
  assert.equal(controls.button.textContent, "Copy permanent link");
  assert.equal(controls.status.attributes.role, "status");
  assert.equal(controls.status.attributes["aria-live"], "polite");
  assert.equal(controls.link.href, new URL(ledgerDetailHref(reset, 2), origin).href);
  await controls.button.click();
  assert.deepEqual(copied, [controls.link.href]);
  assert.equal(controls.status.textContent, "Permanent link copied.");
  assert.equal(controls.link.textContent, "Open permanent link");

  const failed = appendPermanentRecordLink(host, ledgerDetailHref(reset, 3), {
    doc, page:origin, copy:async () => { throw new Error("No clipboard permission"); }
  });
  await failed.button.click();
  assert.match(failed.status.textContent, /Could not copy/);
  assert.equal(failed.link.hidden, false);
  assert.equal(failed.link.href, new URL(ledgerDetailHref(reset, 3), origin).href);
});

test("all published record detail views mount the shared copy control", () => {
  const pages = ["ledger", "transaction", "operation", "account", "contract", "asset"];
  for (const name of pages) {
    const html = readFileSync(new URL("../../web/" + name + ".html", import.meta.url), "utf8");
    const js = readFileSync(new URL("../../web/" + name + "/" + name + "-detail-page.mjs", import.meta.url), "utf8");
    assert.match(html, /id="permanent-record-link"/, name);
    assert.match(js, /appendPermanentRecordLink\(/, name);
  }
  const navigation = readFileSync(new URL("../../web/record/record-navigation.mjs", import.meta.url), "utf8");
  assert.match(navigation, /appendPermanentRecordLink\(/);
});
