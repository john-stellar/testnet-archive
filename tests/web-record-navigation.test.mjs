import test from "node:test";
import assert from "node:assert/strict";
import {relatedRecord, createRecordNavigator} from "../web/record-navigation.mjs";
import {validateIndex} from "../web/search.mjs";

const reset = "2025-06-18", other = "2025-08-14";
const tx = "ab".repeat(32), sibling = "cd".repeat(32);
const batch = (date, source, ledgers) => validateIndex({
  schema:"stellar-testnet-search-v1", reset_date:date,
  artifact_sha256:"ef".repeat(32), source_uri:source,
  ledgers:ledgers.map(([sequence, transaction_hashes]) => ({sequence, transaction_hashes}))
});
const indexes = [
  batch(reset, "first", [[2, []], [3, [tx.toUpperCase(), sibling]]]),
  batch(reset, "second", [[4, []]]),
  batch(other, "other-reset", [[3, [tx]], [4, [sibling]], [5, []]]),
  batch(reset, "overlapping", [[3, [sibling]]])
];

test("ledger relations are reset-qualified and retain separate observations", () => {
  const ledger = relatedRecord(indexes, reset, 3);
  assert.deepEqual(ledger.observations.map(item => [item.source, item.hashes]),
    [["first", [tx, sibling]], ["overlapping", [sibling]]]);
  assert.equal(ledger.previous, 2);
  assert.equal(ledger.next, 4);
  assert.equal(relatedRecord(indexes, reset, 4).next, null);
  assert.equal(relatedRecord(indexes, reset, 2).previous, null);
  assert.deepEqual(relatedRecord(indexes, reset, 5).observations, []);
  assert.equal(relatedRecord(indexes, other, 4).next, 5);
});

test("transaction navigation does not leak into another ledger, reset, or observation", () => {
  const record = relatedRecord(indexes, reset, 3, tx.toUpperCase());
  assert.equal(record.hash, tx);
  assert.deepEqual(record.observations.map(item => item.source), ["first"]);
  assert.deepEqual(relatedRecord(indexes, reset, 4, tx).observations, []);
  assert.deepEqual(relatedRecord(indexes, other, 3, tx).observations.map(item => item.source), ["other-reset"]);
  for (const args of [[reset, 1], ["2025-02-30", 3], [reset, 4294967296], [reset, 3, "invalid"]]) {
    assert.throws(() => relatedRecord(indexes, ...args), /Invalid reset-qualified/);
  }
  const max = batch(reset, "end", [[4294967295, []]]);
  assert.equal(relatedRecord([max], reset, 4294967295).next, null);
});

// Minimal DOM double exercises the actual controls without a browser or
// third-party packages. It records focus and click handlers.
function fakeDocument() {
  const doc = {activeElement:null};
  doc.createElement = tag => ({
    tag, ownerDocument:doc, children:[], attributes:{}, textContent:"", hidden:false,
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(name, handler) { this[name] = handler; },
    focus() { doc.activeElement = this; },
    querySelector(tag) { return this.children.find(node => node.tag === tag); }
  });
  return doc;
}
const descendants = node => [node, ...node.children.flatMap(descendants)];

test("result controls open ledger, transaction, containing and adjacent ledgers without reloading", () => {
  const doc = fakeDocument(), output = doc.createElement("section");
  const results = doc.createElement("h2");
  output.append(results);
  const navigator = createRecordNavigator(output, () => indexes);
  const panel = output.children[1];
  const control = label => descendants(panel).find(node => node.tag === "button" && node.textContent === label);
  const heading = () => panel.children[0].textContent;
  assert.equal(panel.hidden, true);
  navigator.recordButton(reset, 3).click();
  assert.equal(panel.hidden, false);
  assert.equal(heading(), "Ledger 3 · Reset " + reset);
  assert.equal(doc.activeElement, panel.children[0]);
  control(tx).click();
  assert.equal(heading(), "Transaction " + tx + " · Reset " + reset);
  control("Containing ledger 3").click();
  control("Next ledger 4").click();
  assert.equal(heading(), "Ledger 4 · Reset " + reset);
  assert.equal(control("Next ledger 5"), undefined);
  control("Back to search results").click();
  assert.equal(panel.hidden, true);
  assert.equal(doc.activeElement, results);
  navigator.recordButton(other, 3, tx).click();
  assert.equal(heading(), "Transaction " + tx + " · Reset " + other);
  navigator.clear();
  assert.equal(panel.hidden, true);
  assert.deepEqual(panel.children, []);
});

test("header hashes remain observation-specific and legacy fields are explicitly unavailable", () => {
  const first = batch(reset, "first", [[3, []]]);
  first.ledgers[0].ledger_hash = "AB".repeat(32);
  first.ledgers[0].previous_ledger_hash = "00".repeat(32);
  const otherVersion = batch(reset, "second", [[3, []]]);
  otherVersion.ledgers[0].ledger_hash = "cd".repeat(32);
  otherVersion.ledgers[0].previous_ledger_hash = "ef".repeat(32);
  const legacy = batch(reset, "legacy", [[3, []]]);
  const differentReset = batch(other, "other", [[3, []]]);
  differentReset.ledgers[0].ledger_hash = "98".repeat(32);
  const selected = [first, otherVersion, legacy, differentReset].map(validateIndex);
  assert.deepEqual(relatedRecord(selected, reset, 3).observations.map(o => [o.ledgerHash, o.previousLedgerHash]),
    [["ab".repeat(32), "00".repeat(32)], ["cd".repeat(32), "ef".repeat(32)], [null, null]]);
  const doc = fakeDocument(), output = doc.createElement("section");
  const navigator = createRecordNavigator(output, () => selected);
  navigator.recordButton(reset, 3).click();
  const definitions = descendants(output).filter(n => n.tag === "dd").map(n => n.textContent);
  assert.ok(definitions.includes("ab".repeat(32)));
  assert.ok(definitions.includes("00".repeat(32)));
  assert.ok(definitions.includes("cd".repeat(32)));
  assert.ok(!definitions.includes("98".repeat(32)));
  assert.equal(definitions.filter(value => value === "Unavailable — regenerate this index").length, 2);
  for (const field of ["ledger_hash", "previous_ledger_hash"]) {
    for (const value of [null, 0, "", "a".repeat(63), "a".repeat(64) + "\n", "g".repeat(64)]) {
      const malformed = batch(reset, "bad", [[3, []]]);
      malformed.ledgers[0][field] = value;
      assert.throws(() => validateIndex(malformed), /Invalid ledger header hash/);
    }
  }
});
