import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {readIndex, validateIndex, searchIndexes, filterLedgers} from "../../web/search/search.mjs";
import {relatedRecord, createRecordNavigator} from "../../web/record/record-navigation.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {transactionRecordExport} from "../../web/transaction/transaction-download.mjs";

// This file is invoked explicitly by Archive integrity after Python generates
// actual indexes from compressed XDR; no hand-maintained JSON mirror.
const {indexes: raw, expected} = JSON.parse(readFileSync(process.env.HISTORICAL_PRESENTATION_FIXTURE, "utf8"));
const indexes = await Promise.all(raw.map(index => readIndex(new Blob([JSON.stringify(index)]))));
const old = "2025-06-18", next = "2025-08-14";
const [first, second] = expected[0].hashes;
const unknown = "Unavailable in this index — regenerate from XDR";

function fakeDocument() {
  const doc = {activeElement:null, URL:"https://archive.example.test/explorer/search.html?index=local#temporary"};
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
const pairs = dl => Object.fromEntries(dl.children.filter((_, i) => i % 2 === 0)
  .map((node, i) => [node.textContent, dl.children[i * 2 + 1].textContent]));
function navigatorFor(selected) {
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const nav = createRecordNavigator(output, () => selected);
  return {nav, doc, output, details: () => descendants(output).filter(node => node.tag === "dl").map(pairs)};
}

test("real exporter indexes retain reset identity, conflicting observations, and unverified status", () => {
  const hits = searchIndexes(indexes, first.toUpperCase());
  assert.deepEqual(hits.map(row => [row.reset, row.sequence, row.digest]),
    [[old, 2, expected[0].artifact_sha256], [old, 2, expected[1].artifact_sha256],
      [next, 2, expected[2].artifact_sha256]]);
  assert.ok(hits.every(row => row.verification === "Not checked — index only"));
  assert.equal(searchIndexes(indexes, first, next).length, 1);
  assert.deepEqual(searchIndexes(indexes, first, "2025-12-18"), []);
  assert.equal(relatedRecord(indexes, old, 2).next, 3);
  assert.equal(relatedRecord(indexes, next, 2).next, null);
  assert.deepEqual(relatedRecord(indexes, next, 3).observations, []);
  assert.equal(filterLedgers(indexes, {reset:old, protocol:"19"}).matches.length, 1);
});

test("ledger navigation presents exact header values, unsupported resources, zero, and empty records", () => {
  const {nav, output, details, doc} = navigatorFor(indexes);
  nav.recordButton(old, 2).click();
  const rows = details();
  assert.equal(rows.length, 2);
  for (let i = 0; i < 2; i++) {
    assert.equal(rows[i]["Ledger hash"], expected[i].ledger_hash);
    assert.equal(rows[i]["Recorded artifact SHA-256"], expected[i].artifact_sha256);
    assert.equal(rows[i]["ID pool"], "18446744073709551615");
    assert.equal(rows[i]["Total coins (stroops)"], "9223372036854775807");
    assert.equal(rows[i]["Successful transaction count"], 0);
    assert.equal(rows[i]["Failed transaction count"], 2);
    assert.equal(rows[i]["Protocol version"], 18 + i);
    assert.equal(rows[i]["Ledger close time (UTC)"], "1970-01-01T00:00:0" + i + ".000Z");
  }
  assert.equal(rows[0]["Live Soroban state (bytes)"], "Not exposed by this metadata version");
  assert.equal(rows[1]["Live Soroban state (bytes)"], "0");
  assert.equal(rows[1]["Recorded Soroban eviction keys"], 0);
  const nodes = descendants(output);
  assert.equal(nodes.find(node => node.tag === "a" && node.textContent === "Open permanent link").href,
    "https://archive.example.test/explorer/ledger.html#reset=" + old + "&ledger=2");
  assert.ok(nodes.some(node => node.tag === "pre" && node.textContent === expected[0].header_xdr));
  assert.ok(nodes.some(node => /not independently verified/.test(node.textContent)));
  nodes.find(node => node.tag === "button" && node.textContent === "Next ledger 3").click();
  assert.ok(descendants(output).some(node => node.textContent === "No transactions in this indexed ledger."));
  assert.equal(doc.activeElement.textContent, "Ledger 3 · Reset " + old);
  nav.recordButton(next, 2).click();
  assert.equal(descendants(output).find(node => node.tag === "a" && node.textContent === "Open permanent link").href,
    "https://archive.example.test/explorer/ledger.html#reset=" + next + "&ledger=2");
  assert.equal(details()[0]["Live Soroban state (bytes)"], "18446744073709551615");
});

test("transaction detail and JSON export preserve fee-bump apply order, XDR, and submitted operations", () => {
  const {nav, details, output} = navigatorFor(indexes);
  nav.recordButton(old, 2, first).click();
  assert.equal(descendants(output).find(node => node.tag === "a" && node.textContent === "Open permanent link").href,
    "https://archive.example.test/explorer/transaction.html#reset=" + old + "&ledger=2&hash=" + first.toLowerCase());
  const rows = details();
  assert.equal(rows.length, 2);
  for (let i = 0; i < 2; i++) {
    assert.equal(rows[i]["Envelope type"], "Fee-bump");
    assert.equal(rows[i]["Actual fee charged (stroops)"], (9007199254740993n + BigInt(i)).toString());
    assert.equal(rows[i]["Transaction result code"], "txBAD_SEQ (-5)");
    assert.equal(rows[i]["Transaction status"], "Failure");
    assert.equal(rows[i]["Submitted operations (original order)"], 1);
    assert.equal(rows[i]["Operation 0 (zero-based)"], "BUMP_SEQUENCE");
    assert.equal(rows[i]["Transaction envelope XDR (Base64)"], expected[i].envelope_xdr);
    assert.equal(rows[i]["Transaction result XDR (Base64)"], expected[i].result_xdr);
    assert.equal(rows[i]["Transaction metadata XDR (Base64)"], expected[i].metadata_xdr);
  }
  const exported = transactionRecordExport(relatedRecord(indexes, old, 2, first));
  assert.equal(exported.reset_date, old);
  assert.equal(exported.verification, "not_checked");
  assert.deepEqual(exported.observations.map(row => row.transaction_positions), [[0], [0]]);
  assert.deepEqual(exported.observations.map(row => row.artifact_sha256), expected.slice(0, 2).map(row => row.artifact_sha256));
  nav.recordButton(old, 2, second).click();
  assert.equal(details()[0]["Actual fee charged (stroops)"], "0");
  assert.equal(details()[0]["Operation 1 (zero-based)"], "BUMP_SEQUENCE");
});

test("operation pagination retains all repeated operations and source observations", () => {
  const rows = [];
  let cursor = null;
  do {
    const page = operationPage(indexes, cursor, 2);
    assert.ok(page.rows.length <= 2);
    rows.push(...page.rows);
    cursor = page.nextCursor;
    assert.ok(rows.length <= 9, "pagination must terminate without repeating rows");
  } while (cursor);
  assert.deepEqual(rows.map(row => [row.reset, row.ordinal, row.hash, row.position, row.operation, row.type]),
    [2, 0, 1].flatMap(i => [[first, 0, 0], [second, 1, 0], [second, 1, 1]].map(([hash, position, operation]) =>
      [i === 2 ? next : old, i, hash, position, operation, "BUMP_SEQUENCE"])));
});

test("legacy absence stays unknown and corrupt index fields fail closed", () => {
  const legacyIndex = {...raw[0], source_uri:"legacy", ledgers:[{sequence:2, transaction_hashes:[first]}]};
  // This synthetic legacy subset has no original range verification evidence.
  assert.throws(() => validateIndex(legacyIndex), /Invalid record verification evidence/);
  delete legacyIndex.record_verification;
  const legacy = validateIndex(legacyIndex);
  const {nav, details} = navigatorFor([legacy]);
  nav.recordButton(old, 2).click();
  assert.equal(details()[0]["Live Soroban state (bytes)"], unknown);
  assert.equal(details()[0]["Successful transaction count"], unknown);
  nav.recordButton(old, 2, first).click();
  assert.equal(details()[0]["Transaction result code"], unknown);
  assert.equal(details()[0]["Actual fee charged (stroops)"], "Unavailable in this index");
  for (const mutate of [
    row => { row.header_fields.id_pool = Number(row.header_fields.id_pool); },
    row => { row.successful_transaction_count = 1; },
    row => { row.transaction_fees.reverse().pop(); },
    row => { row.transaction_results[first].name = "txSUCCESS"; },
    row => { row.ledger_header.decoded = '{"ledger_seq":{"uint32":"99"}}'; },
    row => { row.transaction_xdr[first].result_xdr = "not base64"; }
  ]) {
    const invalid = structuredClone(raw[0]);
    mutate(invalid.ledgers[0]);
    assert.throws(() => validateIndex(invalid));
  }
});
