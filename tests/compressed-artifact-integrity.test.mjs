import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {checkCompressedArtifact, appendCompressedArtifactCheck, NOT_CHECKED} from "../web/compressed-artifact-integrity.mjs";
import {MAX_ARTIFACT} from "../web/manifest.mjs";

const bytes = new Uint8Array([40, 181, 47, 253, 1, 2, 3]);
const digest = createHash("sha256").update(bytes).digest("hex");
const file = new Blob([bytes]);

test("checks exact selected bytes, not the file name or index assertion", async () => {
  assert.equal(await checkCompressedArtifact(file, digest.toUpperCase()), true);
  assert.equal(await checkCompressedArtifact(new Blob([bytes, "changed"]), digest), false);
  assert.equal(await checkCompressedArtifact(file, "0".repeat(64)), false);
  await assert.rejects(checkCompressedArtifact(file, digest + "\n"), /Invalid recorded/);
  await assert.rejects(checkCompressedArtifact(null, digest), /Select a compressed/);
  await assert.rejects(checkCompressedArtifact({size:MAX_ARTIFACT+1, arrayBuffer() {
    assert.fail("oversized artifact must not be read");
  }}, digest), /browser limit/);
  await assert.rejects(checkCompressedArtifact({size:1, arrayBuffer:async () => new ArrayBuffer(0)}, digest), /changed while reading/);
});

test("observation controls display independent results and discard stale selections", async () => {
  const doc = {createElement(tag) {
    return {tag, ownerDocument:doc, children:[], textContent:"", append(...nodes) {
      this.children.push(...nodes);
    }, setAttribute() {}, addEventListener(event, fn) {this[event] = fn;}};
  }};
  const first = doc.createElement("section"), second = doc.createElement("section");
  appendCompressedArtifactCheck(first, digest);
  appendCompressedArtifactCheck(second, "0".repeat(64));
  const [a,b] = [first,second].map(section => {
    const group = section.children[0];
    return {input:group.children[1].children[0], status:group.children[3]};
  });
  assert.equal(a.status.textContent, NOT_CHECKED);
  a.input.files = [file];
  b.input.files = [file];
  await a.input.change();
  await b.input.change();
  assert.match(a.status.textContent, /matches recorded digest — index unpinned/);
  assert.match(b.status.textContent, /Verification failed/);
  let finish;
  a.input.files = [{size:bytes.byteLength, arrayBuffer:() => new Promise(resolve => {finish = resolve;})}];
  const pending = a.input.change();
  a.input.files = [];
  await a.input.change();
  finish(bytes.buffer);
  await pending;
  assert.equal(a.status.textContent, NOT_CHECKED);
});

test("ledger, transaction, and related-record displays attach a check to each observation", () => {
  for (const name of ["ledger/ledger-detail-page", "transaction/transaction-detail-page", "record/record-navigation"]) {
    const source = readFileSync(new URL("../web/" + name + ".mjs", import.meta.url), "utf8");
    assert.match(source, /import \{appendCompressedArtifactCheck\} from "\.\.\/compressed-artifact-integrity\.mjs"/);
    assert.match(source, /appendCompressedArtifactCheck\((?:section|group), observation\.digest\)/);
  }
});
