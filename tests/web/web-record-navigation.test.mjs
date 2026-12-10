import test from "node:test";
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import {relatedRecord, createRecordNavigator, sourceObjectDetails, archiveDigestDetails, ledgerActivityDetails, recordVerificationDetails} from "../../web/record/record-navigation.mjs";
import {validateIndex} from "../../web/search/search.mjs";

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

test("record digest display preserves separate manifest observations and legacy indexes", () => {
  const first = batch(reset, "first", [[3, [tx]]]);
  const second = batch(reset, "second", [[3, [tx]]]);
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const foreign = batch(other, "foreign", [[3, [tx]]]);
  first.manifest_sha256 = "11".repeat(32);
  second.manifest_sha256 = "22".repeat(32);
  foreign.manifest_sha256 = "33".repeat(32);
  for (const index of [first, second, legacy, foreign]) validateIndex(index);
  for (const hash of [null, tx]) {
    const record = relatedRecord([first, second, legacy, foreign], reset, 3, hash);
    assert.deepEqual(record.observations.map(archiveDigestDetails),
      [first.manifest_sha256, second.manifest_sha256, "Unavailable — regenerate this index"].map(value => [
        ["Recorded artifact SHA-256", first.artifact_sha256], ["Recorded manifest SHA-256", value]
      ]));
  }
  for (const invalid of [null, 42, "ab", "zz".repeat(32)]) {
    assert.throws(() => validateIndex({...first, manifest_sha256:invalid}), /Invalid manifest SHA-256/);
  }
});

// Minimal DOM double exercises the actual controls without a browser or
// third-party packages. It records focus and click handlers.
function fakeDocument() {
  const doc = {activeElement:null, URL:"https://archive.example.test/search.html?cursor=temporary"};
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
  const permanent = () => descendants(panel).find(node => node.tag === "a" && node.textContent === "Open permanent link").href;
  assert.equal(panel.hidden, true);
  navigator.recordButton(reset, 3).click();
  assert.equal(panel.hidden, false);
  assert.equal(heading(), "Ledger 3 · Reset " + reset);
  assert.equal(permanent(), "https://archive.example.test/ledger.html#reset=" + reset + "&ledger=3");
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
  assert.equal(permanent(), "https://archive.example.test/transaction.html#reset=" + other + "&ledger=3&hash=" + tx);
  navigator.clear();
  assert.equal(panel.hidden, true);
  assert.deepEqual(panel.children, []);
});

test("header commitments remain source-specific and legacy indexes remain readable", () => {
  const set = "ab".repeat(32), result = "34".repeat(32), zero = "00".repeat(32);
  const index = batch(reset, "header", [[3, []]]);
  Object.assign(index.ledgers[0], {tx_set_hash: set.toUpperCase(), tx_set_result_hash: result});
  validateIndex(index);
  const conflicting = batch(reset, "different", [[3, []]]);
  Object.assign(conflicting.ledgers[0], {tx_set_hash: zero, tx_set_result_hash: zero});
  validateIndex(conflicting);
  const legacy = batch(reset, "legacy", [[3, []]]);
  const elsewhere = batch(other, "elsewhere", [[3, []]]);
  const selected = [index, conflicting, legacy, elsewhere];
  assert.deepEqual(relatedRecord(selected, reset, 3).observations.map(o =>
    [o.source, o.txSetHash, o.txSetResultHash]), [
    ["header", set, result], ["different", zero, zero], ["legacy", null, null]
  ]);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const navigator = createRecordNavigator(output, () => selected);
  navigator.recordButton(reset, 3).click();
  const details = descendants(output).filter(node => node.tag === "dl");
  assert.equal(details.length, 3);
  for (const [i, expectedSet, expectedResult] of [
    [0, set, result], [1, zero, zero],
    [2, "Unavailable in this index — regenerate from XDR", "Unavailable in this index — regenerate from XDR"]
  ]) {
    const pairs = Object.fromEntries(details[i].children.filter((_, j) => j % 2 === 0)
      .map((node, j) => [node.textContent, details[i].children[j * 2 + 1].textContent]));
    assert.equal(pairs["Transaction-set hash"], expectedSet);
    assert.equal(pairs["Transaction-result set hash"], expectedResult);
  }
  for (const field of ["tx_set_hash", "tx_set_result_hash"]) {
    for (const value of [null, 0, [], "a".repeat(63), "g".repeat(64), "a".repeat(65)]) {
      const invalid = batch(reset, "invalid", [[3, []]]);
      invalid.ledgers[0][field] = value;
      assert.throws(() => validateIndex(invalid), /Invalid ledger header hash/);
    }
  }
});

test("header parameters preserve zeros, uint32 limits, and source-specific omissions", () => {
  const current = batch(reset, "current", [[3, []]]);
  Object.assign(current.ledgers[0], {base_fee:100, base_reserve:5000000, max_tx_set_size:4294967295});
  const partial = batch(reset, "partial", [[3, []]]);
  Object.assign(partial.ledgers[0], {base_fee:0, max_tx_set_size:0});
  const legacy = batch(reset, "legacy", [[3, []]]);
  const elsewhere = batch(other, "other-reset", [[3, []]]);
  const selected = [current, partial, legacy, elsewhere].map(validateIndex);
  assert.deepEqual(relatedRecord(selected, reset, 3).observations.map(o =>
    [o.baseFee, o.baseReserve, o.maxTxSetSize]), [
    [100, 5000000, 4294967295], [0, null, 0], [null, null, null]
  ]);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  createRecordNavigator(output, () => selected).recordButton(reset, 3).click();
  const unavailable = "Unavailable in this index — regenerate from XDR";
  const labels = ["Base fee (stroops)", "Base reserve (stroops)", "Maximum transaction-set size (header limit)"];
  const details = descendants(output).filter(node => node.tag === "dl");
  assert.equal(details.length, 3);
  for (const [i, expected] of [
    [0, [100, 5000000, 4294967295]], [1, [0, unavailable, 0]],
    [2, [unavailable, unavailable, unavailable]]
  ]) {
    const pairs = Object.fromEntries(details[i].children.filter((_, j) => j % 2 === 0)
      .map((node, j) => [node.textContent, details[i].children[j * 2 + 1].textContent]));
    assert.deepEqual(labels.map(label => pairs[label]), expected);
  }
  for (const field of ["base_fee", "base_reserve", "max_tx_set_size"]) {
    for (const value of [null, "100", true, [], {}, -1, 1.5, 4294967296]) {
      const invalid = batch(reset, "invalid", [[3, []]]);
      invalid.ledgers[0][field] = value;
      assert.throws(() => validateIndex(invalid), /Invalid ledger header parameter/);
    }
  }
});

test("missing neighbors are explicitly labeled without links or cross-reset inference", () => {
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const selected = [
    batch(reset, "isolated", [[4, []]]),
    batch(reset, "later", [[6, []]]),
    batch(other, "other-reset", [[3, []], [4, []], [5, []]]),
    batch(reset, "start", [[2, []]]),
    batch(reset, "end", [[4294967295, []]])
  ];
  const navigator = createRecordNavigator(output, () => selected);
  const spans = () => descendants(output).filter(node => node.tag === "span" && node.attributes.role !== "status").map(node => node.textContent);
  navigator.recordButton(reset, 4).click();
  assert.deepEqual(spans(), [
    "Previous ledger 3: missing from the selected indexes for this reset.",
    "Next ledger 5: missing from the selected indexes for this reset."
  ]);
  assert.ok(!descendants(output).some(node => node.tag === "button" && /^(Previous|Next) ledger/.test(node.textContent)));
  navigator.recordButton(reset, 2).click();
  assert.deepEqual(spans(), [
    "Previous ledger: outside the supported ledger sequence range.",
    "Next ledger 3: missing from the selected indexes for this reset."
  ]);
  navigator.recordButton(reset, 4294967295).click();
  assert.deepEqual(spans(), [
    "Previous ledger 4294967294: missing from the selected indexes for this reset.",
    "Next ledger: outside the supported ledger sequence range."
  ]);
  navigator.recordButton(other, 4).click();
  assert.deepEqual(spans(), []);
  assert.ok(descendants(output).some(node => node.tag === "button" && node.textContent === "Next ledger 5"));
  navigator.recordButton(reset, 8).click();
  assert.deepEqual(spans(), []);
});

test("transaction fee observations retain exact amounts, zeros, and unknown values", () => {
  const current = batch(reset, "current", [[3, [sibling, tx.toUpperCase()]]]);
  current.ledgers[0].transaction_fees = [
    {fee_bid_stroops:"100", fee_charged_stroops:"50"},
    {fee_bid_stroops:"9223372036854775807", fee_charged_stroops:"9007199254740993"}
  ];
  const partial = batch(reset, "partial", [[3, [tx]]]);
  partial.ledgers[0].transaction_fees = [{fee_bid_stroops:null, fee_charged_stroops:"0"}];
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const ambiguous = batch(reset, "ambiguous", [[3, [tx, tx.toUpperCase()]]]);
  ambiguous.ledgers[0].transaction_fees = [current.ledgers[0].transaction_fees[0],
    current.ledgers[0].transaction_fees[1]];
  const elsewhere = batch(other, "elsewhere", [[3, [tx]]]);
  const selected = [current, partial, legacy, ambiguous, elsewhere].map(validateIndex);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const navigator = createRecordNavigator(output, () => selected);
  navigator.recordButton(reset, 3, tx).click();
  const details = descendants(output).filter(node => node.tag === "dl");
  const unavailable = "Unavailable in this index";
  assert.equal(details.length, 4);
  const amounts = details.map(node => {
    const pairs = Object.fromEntries(node.children.filter((_, j) => j % 2 === 0)
      .map((child, j) => [child.textContent, node.children[j * 2 + 1].textContent]));
    return [pairs["Fee bid (stroops)"], pairs["Actual fee charged (stroops)"]];
  });
  assert.deepEqual(amounts, [
    ["9223372036854775807", "9007199254740993"], [unavailable, "0"],
    [unavailable, unavailable], [unavailable, unavailable]
  ]);
  for (const field of ["fee_bid_stroops", "fee_charged_stroops"]) {
    for (const value of [0, 1.5, true, "", "01", "-0", "1e2", "1\n", "9223372036854775808", "-9223372036854775809"]) {
      const invalid = batch(reset, "invalid", [[3, [tx]]]);
      invalid.ledgers[0].transaction_fees = [{fee_bid_stroops:"1", fee_charged_stroops:"0", [field]:value}];
      assert.throws(() => validateIndex(invalid), /Invalid transaction fee/);
    }
  }
  for (const values of [null, [], [null], [{fee_bid_stroops:"0"}]]) {
    const invalid = batch(reset, "invalid", [[3, [tx]]]);
    invalid.ledgers[0].transaction_fees = values;
    assert.throws(() => validateIndex(invalid), /Invalid transaction fee/);
  }
});

test("original source object identifiers retain exact keys and reset scope", () => {
  const prefix = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/";
  const key = "FFFFFFFD--2-3.xdr.zst";
  const partitioned = "FFFFFFFF--0-63/fffffffd--2-3.xdr.zstd";
  const source = prefix + reset + "/" + key;
  const second = prefix + reset + "/" + partitioned;
  const rows = [[2,[]],[3,[tx]]];
  const selected = [
    batch(reset,source,rows),
    batch(reset,second,rows),
    batch(reset,prefix + other + "/" + key,rows),
    batch(reset,prefix + reset + "/FFFFFFFC--3.xdr.zst",rows),
    batch(reset,source + "?versionId=123",rows),
    batch(reset,"https://example.invalid/" + key,rows),
    batch(other,prefix + other + "/" + key,rows)
  ];
  for (const hash of [null,tx]) {
    const record = relatedRecord(selected,reset,3,hash);
    assert.deepEqual(record.observations.map(o => o.sourceObject),
      [reset+"/"+key,reset+"/"+partitioned,null,null,null,null]);
    assert.deepEqual(sourceObjectDetails(record.observations[0]),[
      ["Source",source],["Original source object (reset-qualified key)",reset+"/"+key],
      ["Original collection timestamp (UTC)","Unavailable in this index"]
    ]);
    assert.match(sourceObjectDetails(record.observations[2])[1][1],/^Unavailable/);
  }
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const navigator = createRecordNavigator(output,() => selected);
  for (const hash of [null,tx]) {
    navigator.recordButton(reset,3,hash).click();
    const links = descendants(output).filter(node =>
      node.tag === "a" && node.textContent === "Download original compressed artifact");
    assert.deepEqual(links.map(node => node.href), [source,second]);
    assert.ok(links.every(node => node.target === "_blank" && node.rel === "noopener noreferrer"));
    assert.equal(descendants(output).filter(node => node.tag === "dd" &&
      node.textContent === "Unavailable — no exact matching public artifact").length,4);
  }
  navigator.recordButton(other,3,tx).click();
  assert.deepEqual(descendants(output).filter(node => node.tag === "a" &&
    node.textContent === "Download original compressed artifact").map(node => node.href),
    [prefix + other + "/" + key]);
  navigator.recordButton(reset,3,tx).click();
  const values = descendants(output).filter(node => node.tag === "dd").map(node => node.textContent);
  assert.ok(values.includes(reset+"/"+key));
  assert.ok(values.includes(reset+"/"+partitioned));
  assert.ok(values.some(value => typeof value === "string" && value.startsWith("Unavailable — source URI")));
  assert.equal(relatedRecord(selected,other,3).observations[0].sourceObject,other+"/"+key);
});

test("standalone ledger and transaction details share the artifact link display", () => {
  for (const name of ["ledger/ledger-detail-page.mjs","transaction/transaction-detail-page.mjs"]) {
    const page = readFileSync(new URL("../../web/" + name,import.meta.url),"utf8");
    assert.match(page,/\.\.\.sourceObjectDetails\(observation\)/);
    assert.match(page,/appendOriginalArtifact\(document, metadata, observation\)/);
  }
});

test("transaction sources are exact, hash-specific, and reset-qualified", () => {
  const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB7777777777776NSK";
  const first = batch(reset, "first", [[3, [tx.toUpperCase(), sibling]]]);
  first.ledgers[0].transaction_sources = {
    [tx]: {source_account:muxed, sequence_number:"9223372036854775807"},
    [sibling]: {source_account:source, sequence_number:"-9223372036854775808"}
  };
  validateIndex(first);
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const elsewhere = batch(other, "elsewhere", [[3, [tx]]]);
  elsewhere.ledgers[0].transaction_sources = {
    [tx]: {source_account:source, sequence_number:"5"}
  };
  validateIndex(elsewhere);
  const selected = [first, legacy, elsewhere];
  assert.deepEqual(relatedRecord(selected, reset, 3, tx).observations.map(o => o.transactionSource),
    [first.ledgers[0].transaction_sources[tx], null]);
  assert.equal(relatedRecord(selected, reset, 3, sibling).observations[0].transactionSource.sequence_number,
    "-9223372036854775808");
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  createRecordNavigator(output, () => selected).recordButton(reset, 3, tx).click();
  const details = descendants(output).filter(node => node.tag === "dd").map(node => node.textContent);
  assert.ok(details.includes(muxed));
  assert.ok(details.includes("9223372036854775807"));
  assert.ok(details.includes("Unavailable in this index — regenerate from XDR"));
  assert.ok(!details.includes(source));
  for (const value of [null, 1, "01", "-0", "1\n", "1e3", "9223372036854775808", "-9223372036854775809"]) {
    const invalid = structuredClone(first);
    invalid.ledgers[0].transaction_sources[tx].sequence_number = value;
    assert.throws(() => validateIndex(invalid), /Invalid transaction source metadata/);
  }
  for (const value of [null, "G".repeat(56), "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"]) {
    const invalid = structuredClone(first);
    invalid.ledgers[0].transaction_sources[tx].source_account = value;
    assert.throws(() => validateIndex(invalid), /Invalid transaction source metadata/);
  }
  const invalid = structuredClone(first);
  invalid.ledgers[0].transaction_sources["ef".repeat(32)] = {source_account:source, sequence_number:"1"};
  assert.throws(() => validateIndex(invalid), /Invalid transaction source metadata/);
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
  const legacyDetails = descendants(output).filter(node => node.tag === "dl").at(-1);
  for (const label of ["Ledger hash", "Previous ledger hash"]) {
    const position = legacyDetails.children.findIndex(node => node.tag === "dt" && node.textContent === label);
    assert.ok(position >= 0);
    assert.equal(legacyDetails.children[position + 1].textContent, "Unavailable — regenerate this index");
  }
  for (const field of ["ledger_hash", "previous_ledger_hash"]) {
    for (const value of [null, 0, "", "a".repeat(63), "a".repeat(64) + "\n", "g".repeat(64)]) {
      const malformed = batch(reset, "bad", [[3, []]]);
      malformed.ledgers[0][field] = value;
      assert.throws(() => validateIndex(malformed), /Invalid ledger header hash/);
    }
  }
});

test("ledger outcomes distinguish mixed, empty, and legacy observations", () => {
  const mixed = batch(reset, "mixed", [[3, [tx, sibling]]]);
  Object.assign(mixed.ledgers[0], {successful_transaction_count: 1, failed_transaction_count: 1});
  const empty = batch(reset, "empty", [[3, []]]);
  Object.assign(empty.ledgers[0], {successful_transaction_count: 0, failed_transaction_count: 0});
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const selected = [validateIndex(mixed), validateIndex(empty), legacy];
  assert.deepEqual(relatedRecord(selected, reset, 3).observations.map(o =>
    [o.successfulTransactionCount, o.failedTransactionCount]), [[1, 1], [0, 0], [null, null]]);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  createRecordNavigator(output, () => selected).recordButton(reset, 3).click();
  const details = descendants(output).filter(node => node.tag === "dl");
  for (const [i, expected] of [[0, 1], [1, 0], [2, "Unavailable in this index — regenerate from XDR"]]) {
    const pairs = Object.fromEntries(details[i].children.filter((_, j) => j % 2 === 0)
      .map((node, j) => [node.textContent, details[i].children[j * 2 + 1].textContent]));
    assert.equal(pairs["Successful transaction count"], expected);
    assert.equal(pairs["Failed transaction count"], expected);
  }
  for (const counts of [
    {successful_transaction_count: 0}, {failed_transaction_count: 0},
    {successful_transaction_count: 1, failed_transaction_count: 0},
    {successful_transaction_count: -1, failed_transaction_count: 1},
    {successful_transaction_count: 0.5, failed_transaction_count: 0.5},
    {successful_transaction_count: "0", failed_transaction_count: 0},
    {successful_transaction_count: null, failed_transaction_count: 0},
    {successful_transaction_count: Number.MAX_SAFE_INTEGER + 1, failed_transaction_count: 0}
  ]) {
    const invalid = batch(reset, "invalid", [[3, []]]);
    Object.assign(invalid.ledgers[0], counts);
    assert.throws(() => validateIndex(invalid), /Invalid transaction outcome counts/);
  }
});

test("decoded header and original XDR remain per-observation and render as text", () => {
  const index = batch(reset, "header", [[3, []]]);
  const header = {decoded: JSON.stringify({ledger_seq:{uint32:"3"}, example:"<img src=x>"}),
    xdr:"AAAAAw=="};
  index.ledgers[0].ledger_header = header;
  validateIndex(index);
  const selected = [index, batch(reset, "legacy", [[3, []]]), batch(other, "other", [[3, []]])];
  assert.deepEqual(relatedRecord(selected, reset, 3).observations.map(o => o.ledgerHeader), [header, null]);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  createRecordNavigator(output, () => selected).recordButton(reset, 3).click();
  assert.deepEqual(descendants(output).filter(node => node.tag === "pre").map(node => node.textContent),
    [header.decoded, header.xdr]);
  assert.equal(descendants(output).filter(node => node.tag === "img").length, 0);
  for (const value of [null, {}, {...header, xdr:"not xdr"}, {...header, xdr:"AA=="},
    {...header, xdr:"AAAAAw"}, {...header, decoded:"[]"}, {...header, decoded:'{"ledger_seq":{"uint32":"4"}}'}]) {
    index.ledgers[0].ledger_header = value;
    assert.throws(() => validateIndex(index), /Invalid decoded ledger header or XDR/);
  }
});

test("ledger activity counts distinguish zero, missing, and source-specific observations", () => {
  const current = batch(reset, "current", [[3, [tx]]]);
  Object.assign(current.ledgers[0], {operation_count: 3, event_count: 0});
  const partial = batch(reset, "partial", [[3, [tx]]]);
  partial.ledgers[0].event_count = 2;
  const legacy = batch(reset, "legacy", [[3, []]]);
  const elsewhere = batch(other, "elsewhere", [[3, []]]);
  elsewhere.ledgers[0].operation_count = 99;
  const selected = [current, partial, legacy, elsewhere].map(validateIndex);
  const observations = relatedRecord(selected, reset, 3).observations;
  const unavailable = "Unavailable in this index — regenerate from XDR if available";
  assert.deepEqual(observations.map(o => ledgerActivityDetails(o).map(pair => pair[1])),
    [[3, 0], [unavailable, 2], [unavailable, unavailable]]);
  for (const field of ["operation_count", "event_count"]) {
    for (const value of [null, -1, 1.5, "2", true, [], Number.MAX_SAFE_INTEGER + 1]) {
      const invalid = batch(reset, "invalid", [[3, []]]);
      invalid.ledgers[0][field] = value;
      assert.throws(() => validateIndex(invalid), /Invalid ledger activity count/);
    }
  }
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const navigator = createRecordNavigator(output, () => selected);
  navigator.recordButton(reset, 3).click();
  const details = descendants(output).filter(node => node.tag === "dl");
  assert.deepEqual(details.map(dl => {
    const fields = Object.fromEntries(dl.children.filter((_, i) => i % 2 === 0)
      .map((node, i) => [node.textContent, dl.children[i * 2 + 1].textContent]));
    return [fields["Operation count"], fields["Recorded event count (excluding diagnostics)"]];
  }), [[3, 0], [unavailable, 2], [unavailable, unavailable]]);
});

test("ledger navigation renders chain comparisons for each observation, not transactions", () => {
  const left = batch(reset, "left", [[2, []]]);
  left.ledgers[0].ledger_hash = "ab".repeat(32);
  const middle = batch(reset, "middle", [[3, [tx]]]);
  middle.ledgers[0].previous_ledger_hash = "ab".repeat(32);
  middle.ledgers[0].ledger_hash = "cd".repeat(32);
  const conflicting = batch(reset, "conflicting", [[3, []]]);
  conflicting.ledgers[0].previous_ledger_hash = "ef".repeat(32);
  const right = batch(reset, "right", [[4, []]]);
  right.ledgers[0].previous_ledger_hash = "cd".repeat(32);
  const selected = [left, middle, conflicting, right].map(validateIndex);
  const doc = fakeDocument(), output = doc.createElement("section");
  const navigator = createRecordNavigator(output, () => selected);
  navigator.recordButton(reset, 3).click();
  const details = descendants(output).filter(node => node.tag === "dl").map(node =>
    Object.fromEntries(node.children.filter((_, j) => j % 2 === 0)
      .map((child, j) => [child.textContent, node.children[j * 2 + 1].textContent])));
  assert.match(details[0]["Previous-ledger chain link"], /^Match/);
  assert.match(details[0]["Next-ledger chain link"], /^Match/);
  assert.match(details[1]["Previous-ledger chain link"], /^Mismatch/);
  assert.match(details[1]["Next-ledger chain link"], /hashes unavailable/);
  assert.match(details[0]["Chain verification basis"], /not independently verified/);
  navigator.recordButton(reset, 3, tx).click();
  assert.ok(!descendants(output).some(node => node.tag === "dt" && node.textContent === "Previous-ledger chain link"));
  const page = readFileSync(new URL("../../web/ledger/ledger-detail-page.mjs", import.meta.url), "utf8");
  assert.ok(page.includes("...ledgerChainDetails(indexes, reset, sequence, observation)"));
});

test("original collection timestamps retain exact per-observation UTC provenance", () => {
  const first = "2025-06-19T12:34:56.123456+00:00";
  const second = "2025-06-20T00:00:00Z";
  const rows = [[3,[tx]]];
  const selected = [
    validateIndex({...batch(reset,"first",rows), captured_at_utc:first}),
    validateIndex({...batch(reset,"second",rows), captured_at_utc:second}),
    batch(reset,"legacy",rows),
    validateIndex({...batch(other,"other-reset",rows), captured_at_utc:"2025-08-15T00:00:00.000Z"})
  ];
  for (const hash of [null,tx]) {
    const record = relatedRecord(selected,reset,3,hash);
    assert.deepEqual(record.observations.map(o => o.capturedAt),[first,second,null]);
    assert.deepEqual(record.observations.map(o => sourceObjectDetails(o).at(-1)),[
      ["Original collection timestamp (UTC)",first],
      ["Original collection timestamp (UTC)",second],
      ["Original collection timestamp (UTC)","Unavailable in this index"]
    ]);
    const doc = fakeDocument(), output = doc.createElement("section");
    output.append(doc.createElement("h2"));
    createRecordNavigator(output,() => selected).recordButton(reset,3,hash).click();
    const values = descendants(output).filter(node => node.tag === "dd").map(node => node.textContent);
    assert.ok(values.includes(first));
    assert.ok(values.includes(second));
    assert.ok(values.includes("Unavailable in this index"));
    assert.ok(!values.includes("2025-08-15T00:00:00.000Z"));
  }
  for (const stamp of [null, 0, "", "2025-02-30T12:00:00Z", "2025-06-19T12:00:00+01:00",
    "2025-06-19T24:00:00Z", "2025-06-19", "<script>"]) {
    assert.throws(() => validateIndex({...batch(reset,"bad",rows),captured_at_utc:stamp}), /Invalid UTC capture timestamp/);
  }
});

test("transaction detail shows observation-specific application positions and ledger close timestamps", () => {
  const first = batch(reset, "first", [[3, [sibling, tx.toUpperCase(), tx]]]);
  first.ledgers[0].close_time = "1700000000";
  const different = batch(reset, "different", [[3, [tx, sibling]]]);
  different.ledgers[0].close_time = 1700000001;
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const elsewhere = batch(other, "elsewhere", [[3, [tx]]]);
  elsewhere.ledgers[0].close_time = "18446744073709551615";
  const selected = [first, different, legacy, elsewhere].map(validateIndex);
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  const navigator = createRecordNavigator(output, () => selected);
  const details = () => descendants(output).filter(node => node.tag === "dl").map(node =>
    Object.fromEntries(node.children.filter((_, j) => j % 2 === 0)
      .map((term, j) => [term.textContent, node.children[j * 2 + 1].textContent])));
  const position = "Ledger position (zero-based application order)";
  const timestamp = "Transaction timestamp (ledger close time, UTC)";
  navigator.recordButton(reset, 3, tx).click();
  assert.deepEqual(details().map(row => [row[position], row[timestamp]]), [
    ["1, 2", "2023-11-14T22:13:20Z"],
    ["0", "2023-11-14T22:13:21Z"],
    ["0", "Unavailable in this index — regenerate from XDR"]
  ]);
  navigator.recordButton(other, 3, tx).click();
  assert.deepEqual(details().map(row => [row[position], row[timestamp]]), [
    ["0", "18446744073709551615 Unix seconds (outside supported UTC calendar range)"]
  ]);
  for (const value of [null, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, "01", "18446744073709551616", "1e9", []]) {
    const invalid = batch(reset, "invalid", [[3, [tx]]]);
    invalid.ledgers[0].close_time = value;
    assert.throws(() => validateIndex(invalid), /Invalid ledger close time/);
  }
});

test("record verification is an exporter claim scoped to each observation", () => {
  const current = batch(reset, "current", [[2, []], [3, [tx]]]);
  const legacy = batch(reset, "legacy", [[3, [tx]]]);
  const otherReset = batch(other, "other", [[3, [tx]]]);
  const evidence = {xdr:"canonical-round-trip", sequence:"exact-inclusive-range", first:2, last:3};
  current.record_verification = evidence;
  validateIndex(current);
  const selected = [current, legacy, otherReset];
  const record = relatedRecord(selected, reset, 3);
  assert.equal(record.observations.length, 2);
  assert.deepEqual(recordVerificationDetails(record.observations[0]), [
    ["XDR decoding", "Passed at index export (recorded only; canonical round-trip)"],
    ["Ledger sequence verification", "Passed at index export (recorded only; exact range 2–3)"]
  ]);
  assert.ok(recordVerificationDetails(record.observations[1]).every(([, value]) => value.startsWith("Not recorded")));
  for (const invalid of [null, [], {}, {...evidence, first:3}, {...evidence, last:4},
    {...evidence, xdr:true}, {...evidence, sequence:"passed"}]) {
    assert.throws(() => validateIndex({...current, record_verification:invalid}), /Invalid record verification/);
  }
  const doc = fakeDocument(), output = doc.createElement("section");
  output.append(doc.createElement("h2"));
  createRecordNavigator(output, () => selected).recordButton(reset, 3).click();
  const displayed = descendants(output).filter(node => node.tag === "dd").map(node => node.textContent);
  assert.ok(displayed.includes("Passed at index export (recorded only; exact range 2–3)"));
  assert.ok(displayed.includes("Not recorded — regenerate this index from XDR"));
  const page = readFileSync(new URL("../../web/ledger/ledger-detail-page.mjs", import.meta.url), "utf8");
  assert.match(page, /\.\.\.recordVerificationDetails\(observation\)/);
  assert.match(page, /Not checked — index only/);
});
