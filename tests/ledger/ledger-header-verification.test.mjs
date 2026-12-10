import assert from "node:assert/strict";
import test from "node:test";
import {createHash, webcrypto} from "node:crypto";
import {verifyLedgerHeaderHash, appendLedgerHeader} from "../../web/ledger/ledger-header-display.mjs";

const bytes = Buffer.from("00000003", "hex");
const header = {xdr:bytes.toString("base64"), decoded:'{"ledger_seq":{"uint32":"3"}}'};
const hash = createHash("sha256").update(bytes).digest("hex");

test("hash the decoded bytes, not their base64 or JSON representation", async () => {
  assert.match(await verifyLedgerHeaderHash(header, hash.toUpperCase(), webcrypto), /^Match —/);
  assert.match(await verifyLedgerHeaderHash(header, "f".repeat(64), webcrypto), /^Mismatch —/);
  const changed = {...header, xdr:"AAAAAg=="};
  assert.match(await verifyLedgerHeaderHash(changed, hash, webcrypto), /^Mismatch —/);
  assert.match(await verifyLedgerHeaderHash({...header, decoded:"different"}, hash, webcrypto), /^Match —/);
});

test("missing, malformed, and unavailable verification never report a match", async () => {
  for (const [entry, recorded] of [[null, hash], [header, null], [header, "bad"],
    [{xdr:"AA=="}, hash], [{xdr:"!!!!"}, hash], [{xdr:"AAAAAw"}, hash]]) {
    assert.match(await verifyLedgerHeaderHash(entry, recorded, webcrypto), /^Unavailable —/);
  }
  assert.match(await verifyLedgerHeaderHash(header, hash, null), /^Unavailable —/);
  assert.match(await verifyLedgerHeaderHash(header, hash, {subtle:{digest:async () => {
    throw new Error("unsupported");
  }}}), /^Unavailable —/);
});

test("each rendered observation receives its own status", async () => {
  const doc = {createElement:tag => ({tag, textContent:"", setAttribute() {}})};
  const parent = () => ({ownerDocument:doc, children:[], append(node) {this.children.push(node);}});
  const matching = parent(), differing = parent(), legacy = parent();
  appendLedgerHeader(matching, header, hash);
  appendLedgerHeader(differing, header, "f".repeat(64));
  appendLedgerHeader(legacy, null, null);
  // Web Crypto completes asynchronously; wait for the status nodes to settle.
  for (let i = 0; i < 100 && [matching,differing,legacy].some(p => p.children[1].textContent.startsWith("Checking")); i++) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  assert.match(matching.children[1].textContent, /^Match —/);
  assert.match(differing.children[1].textContent, /^Mismatch —/);
  assert.match(legacy.children[1].textContent, /^Unavailable —/);
});
