import test from "node:test";
import assert from "node:assert/strict";
import {prepareResultTables, restoreFormFocus} from "../../web/accessibility.mjs";

function wrapper(id, label = null, hasTable = true) {
  const table = {
    tBodies: id === null ? [] : [{id}],
    getAttribute(name) {
      assert.equal(name, "aria-label");
      return label;
    }
  };
  return {
    attributes: {},
    tabIndex: -1,
    querySelector(selector) {
      assert.equal(selector, "table");
      return hasTable ? table : null;
    },
    setAttribute(name, value) { this.attributes[name] = value; }
  };
}

function prepare(wrappers) {
  prepareResultTables({querySelectorAll(selector) {
    assert.equal(selector, ".table-wrap");
    return wrappers;
  }});
}

test("shared result-table component exposes every named region to keyboard users", () => {
  const cases = [
    ["coverage-rows", "Recorded ledger coverage by reset"],
    ["catalog-rows", "Individual manifests"],
    ["search-rows", "Matching ledger records"],
    ["recent-ledgers", "Recent ledgers"],
    ["recent-transactions", "Recent transactions"]
  ];
  const wrappers = cases.map(([id]) => wrapper(id));
  prepare(wrappers);
  prepare(wrappers);
  for (const [i, [, name]] of cases.entries()) {
    assert.equal(wrappers[i].tabIndex, 0);
    assert.deepEqual(wrappers[i].attributes, {role: "region", "aria-label": name});
  }
});

test("explicit table labels override defaults and support tables without a body", () => {
  const custom = wrapper("search-rows", "Custom results");
  const noBody = wrapper(null, "Summary");
  const fallback = wrapper("catalog-rows", "");
  prepare([custom, noBody, fallback]);
  assert.deepEqual([custom, noBody, fallback].map(item => item.attributes["aria-label"]),
    ["Custom results", "Summary", "Individual manifests"]);
  assert.ok([custom, noBody, fallback].every(item => item.tabIndex === 0));
});

test("unnamed and non-table wrappers retain their original attributes", () => {
  const skipped = [wrapper("unrecognized"), wrapper(null), wrapper("search-rows", null, false)];
  for (const item of skipped) item.attributes = {role: "group", "aria-label": "Original"};
  prepare(skipped);
  for (const item of skipped) {
    assert.equal(item.tabIndex, -1);
    assert.deepEqual(item.attributes, {role: "group", "aria-label": "Original"});
  }
});

function focusFixture() {
  const root = {body: {}, documentElement: {}};
  root.activeElement = root.body;
  let calls = 0;
  const control = {isConnected: true, focus() { calls++; root.activeElement = this; }};
  const form = {contains: candidate => candidate === control};
  return {root, control, form, calls: () => calls};
}

test("form focus returns after browser blur to body or document element", () => {
  for (const target of ["body", "documentElement"]) {
    const {root, control, form, calls} = focusFixture();
    root.activeElement = root[target];
    restoreFormFocus(control, form, root);
    assert.equal(root.activeElement, control);
    assert.equal(calls(), 1);
    restoreFormFocus(control, form, root);
    assert.equal(calls(), 1);
  }
});

test("form focus never interrupts navigation to another control", () => {
  const {root, control, form, calls} = focusFixture();
  const other = {};
  root.activeElement = other;
  restoreFormFocus(control, form, root);
  assert.equal(root.activeElement, other);
  assert.equal(calls(), 0);
});

test("form focus ignores missing, removed, and disconnected controls", () => {
  const {root, control, form, calls} = focusFixture();
  restoreFormFocus(null, form, root);
  restoreFormFocus(control, {contains: () => false}, root);
  control.isConnected = false;
  restoreFormFocus(control, form, root);
  assert.equal(root.activeElement, root.body);
  assert.equal(calls(), 0);
});
