import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {researchCitation, createCitationView} from "../web/research-citation.mjs";

const reset = "2025-06-18", accessed = "2026-12-07", hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const root = "https://testnet-archive-web.vercel.app/";

test("citation URLs use the published root and full reset-qualified identity", () => {
  const examples = [
    ["ledger", {sequence:2}, "ledger.html#reset=" + reset + "&ledger=2"],
    ["transaction", {sequence:2,hash}, "transaction.html#reset=" + reset + "&ledger=2&hash=" + hash],
    ["operation", {sequence:2,hash,position:0,operation:1}, "operation.html#reset=" + reset + "&ledger=2&hash=" + hash + "&position=0&operation=1"],
    ["account", {account}, "account.html#reset=" + reset + "&account=" + account],
    ["account", {account:muxed}, "account.html#reset=" + reset + "&account=" + muxed],
    ["contract", {contract}, "contract.html#reset=" + reset + "&contract=" + contract],
    ["asset", {type:"credit",code:"XlM",issuer:account}, "asset.html#reset=" + reset + "&type=credit&code=XlM&issuer=" + account],
    ["batch", {key}, "downloads.html?reset=" + reset + "&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst"]
  ];
  for (const [kind, fields, href] of examples) {
    const citation = researchCitation(kind, {reset,...fields}, accessed);
    assert.ok(citation.includes("Permanent URL: " + root + href + "\n"), kind);
    assert.ok(citation.includes("Testnet reset: " + reset + "\n"));
    assert.ok(citation.includes("Accessed (UTC): " + accessed));
    assert.match(citation, /reference only/);
    assert.notEqual(citation, researchCitation(kind, {reset:"2025-08-14",...fields}, accessed));
    assert.throws(() => researchCitation(kind, {...fields}, accessed));
  }
  assert.throws(() => researchCitation("ledger", {reset,sequence:2}, "2026-02-30"));
});

test("observation citations retain recorded digests without claiming verification or exposing arbitrary sources", () => {
  const ref = {reset,sequence:2};
  const first = researchCitation("ledger", ref, accessed, {
    digest:hash.toUpperCase(),sourceObject:reset + "/" + key,
    source:"https://secret.invalid/?signature=private", localPath:"/private/file"
  });
  assert.ok(first.includes("Recorded artifact SHA-256: " + hash));
  assert.ok(first.includes("Original source object: " + reset + "/" + key));
  assert.match(first, /not an independent verification/);
  assert.doesNotMatch(first, /secret\.invalid|signature=|\/private\/file/);
  const other = researchCitation("ledger", ref, accessed, {
    digest:"cd".repeat(32),sourceObject:"2025-08-14/" + key
  });
  assert.notEqual(first,other);
  assert.doesNotMatch(other, /Original source object/);
  const bad = researchCitation("ledger", ref, accessed, {
    digest:"invalid",sourceObject:reset + "/" + key + "?secret=1"
  });
  assert.match(bad, /SHA-256: Unavailable/);
  assert.doesNotMatch(bad, /secret=|Original source object/);
});

test("citation view is selectable, clears stale text, and refreshes the reset", () => {
  const doc = {createElement(tag) {
    return {tag,children:[],append(...nodes) { this.children.push(...nodes); },
      addEventListener(event, fn) { this[event] = fn; },
      focus() { this.focused = true; },select() { this.selected = true; }};
  }};
  const parent = doc.createElement("section");
  parent.ownerDocument = doc;
  const view = createCitationView(parent);
  const section = parent.children[0], [label,button] = section.children, field = label.children[0];
  assert.equal(section.hidden,true);
  assert.equal(field.readOnly,true);
  view.show("ledger",{reset,sequence:2});
  assert.equal(section.hidden,false);
  assert.match(field.value,/ledger=2/);
  button.click();
  assert.equal(field.focused,true);
  assert.equal(field.selected,true);
  view.clear();
  assert.equal(field.value,"");
  assert.equal(section.hidden,true);
  view.show("ledger",{reset:"2025-08-14",sequence:3});
  assert.doesNotMatch(field.value,/2025-06-18/);
  assert.match(field.value,/ledger=3/);
});

test("all existing detail routes and the batch page install the citation view", () => {
  for (const page of ["ledger","transaction","operation","account","contract","asset","download"]) {
    const name = page === "download" ? "download-page" : page + "/" + page + "-detail-page";
    const source = readFileSync(new URL("../web/" + name + ".mjs", import.meta.url),"utf8");
    assert.match(source,/createCitationView\(/);
    assert.match(source,/citation\.clear\(\)/);
    assert.match(source,/citation\.show\(/);
  }
});
