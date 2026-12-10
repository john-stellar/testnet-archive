import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const context = vm.createContext({});
vm.runInContext(readFileSync(new URL("../../tools/imports/import-batch-selection.js", import.meta.url), "utf8"), context);
const batch = (reset, key = "FFFFFFFD--2.xdr.zst") => ({
  reset_date: reset, relative_key: key,
  object_key: "v1.1/stellar/ledgers/testnet/" + reset + "/" + key
});
function element() {
  return {children: [], dataset: {}, listeners: {}, disabled: false,
    append(child) { this.children.push(child); },
    replaceChildren() { this.children = []; },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    focus() {}, fire(name) { this.listeners[name](); }};
}
function picker(scan, batches, storage) {
  const boxes = batches.map(batch => Object.assign(element(), {dataset: {batch: JSON.stringify(batch)}}));
  const controls = Object.fromEntries(["#batch-selected", "#batch-clear", "#batch-status", "#batch-draft"]
    .map(name => [name, element()]));
  const root = {dataset: {scan}, ownerDocument: {querySelectorAll: () => boxes, createElement: element},
    querySelector: name => controls[name]};
  context.attachBatchSelection(root, storage);
  return {boxes, controls, draft: () => JSON.parse(controls["#batch-draft"].value)};
}
test("select, persist across pages, remove, clear, and isolate scan changes", () => {
  let saved;
  const storage = {getItem: () => saved, setItem: (_, value) => {saved = value;}};
  const first = batch("2025-06-18");
  const second = batch("2025-09-01");
  const a = picker("2", [first], storage);
  a.boxes[0].checked = true;
  a.boxes[0].fire("change");
  assert.deepEqual(a.draft(), {scan_id: "2", batches: [first]});
  const b = picker("2", [second], storage);
  b.boxes[0].checked = true;
  b.boxes[0].fire("change");
  assert.deepEqual(b.draft().batches, [first, second]);
  const c = picker("2", [first], storage);
  assert.equal(c.boxes[0].checked, true);
  c.controls["#batch-selected"].children[0].children[0].fire("click");
  assert.deepEqual(c.draft().batches, [second]);
  assert.equal(c.boxes[0].checked, false);
  c.controls["#batch-clear"].fire("click");
  assert.deepEqual(c.draft().batches, []);
  c.boxes[0].checked = true;
  c.boxes[0].fire("change");
  assert.deepEqual(picker("3", [first], storage).draft().batches, []);
});
test("malformed storage and unavailable storage remain safe local drafts", () => {
  const a = picker("2", [batch("2025-06-18")], null);
  a.boxes[0].checked = true;
  a.boxes[0].fire("change");
  assert.equal(a.draft().batches.length, 1);
  assert.match(a.controls["#batch-status"].textContent, /only on this page/);
  const b = picker("2", [], {getItem: () => "{oops", setItem() {}});
  assert.deepEqual(b.draft().batches, []);
});
