import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../../tools/imports/import-range-selection.js", import.meta.url), "utf8");
const context = {document: {getElementById: () => null}};
runInNewContext(script, context);
const choose = context.selectedLedgerRange;
const option = {value: "2025-06-18", dataset: {first: "2", last: "100"}};

test("inclusive range selection preserves the reset identity and exact bounds", () => {
  assert.equal(JSON.stringify(choose(option, "10", "20")),
    '{"reset_date":"2025-06-18","first_ledger":10,"last_ledger":20}');
  assert.equal(choose(option, "2", "2").last_ledger, 2);
  assert.equal(choose(option, "100", "100").first_ledger, 100);
  assert.notEqual(choose({...option, value: "2024-12-18"}, "10", "20").reset_date,
    choose(option, "10", "20").reset_date);
});

test("reject absent reset, invalid or reversed bounds, and values outside the observed reset", () => {
  assert.throws(() => choose(null, "2", "3"));
  assert.throws(() => choose({value: ""}, "2", "3"));
  for (const [first, last] of [["", "2"], ["2", ""], ["1", "2"], ["3", "2"],
    ["2", "101"], ["2", "4294967296"], ["2.0", "3"], ["2e1", "30"], [" 2", "3"], ["+2", "3"]]) {
    assert.throws(() => choose(option, first, last));
  }
  const newer = {...option, dataset: {first: "50", last: "4294967295"}};
  assert.throws(() => choose(newer, "49", "50"));
  assert.equal(choose(newer, "4294967295", "4294967295").last_ledger, 4294967295);
});

test("dashboard controls add and remove independent reset-qualified ranges without submission", () => {
  function element() {
    return {value: "", textContent: "", children: [], handlers: {},
      addEventListener(event, fn) { this.handlers[event] = fn; },
      append(child) { this.children.push(child); }, replaceChildren() { this.children = []; },
      focus() {}, fire(event) { this.handlers[event](); }};
  }
  const fields = Object.fromEntries(["reset", "first", "last", "add", "list", "status", "draft"]
    .map(id => [`#range-${id}`, element()]));
  const root = {querySelector: id => fields[id], ownerDocument: {createElement: element}};
  const reset = fields["#range-reset"], first = fields["#range-first"], last = fields["#range-last"];
  const add = fields["#range-add"], output = fields["#range-draft"], list = fields["#range-list"];
  reset.options = [{value: ""}, option, {...option, value: "2024-12-18"}];
  reset.selectedIndex = 0;
  context.attachLedgerRangeSelection(root);
  assert.equal(add.disabled, true);
  reset.selectedIndex = 1;
  reset.fire("change");
  first.value = "10"; last.value = "20";
  add.fire("click"); add.fire("click");
  assert.equal(JSON.parse(output.value).length, 1);
  reset.selectedIndex = 2;
  reset.fire("change");
  assert.equal(first.value, "");
  first.value = "10"; last.value = "20";
  add.fire("click");
  assert.equal(JSON.parse(output.value).length, 2);
  assert.equal(list.children.length, 2);
  assert.equal(list.children[0].children[1].href, "/admin/imports/boundary-preview/2025-06-18/10/20");
  assert.equal(list.children[1].children[1].href, "/admin/imports/boundary-preview/2024-12-18/10/20");
  assert.equal(list.children[0].children[1].target, "_blank");
  list.children[0].children[0].fire("click");
  assert.equal(JSON.parse(output.value)[0].reset_date, "2024-12-18");
});
