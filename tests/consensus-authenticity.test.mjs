import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const read = name => readFileSync(new URL("../web/" + name + ".html", import.meta.url), "utf8");

test("coverage exposes the consensus assessment independently of coverage data", () => {
  const html = read("coverage");
  const section = html.match(/<section class="panel" id="consensus-authenticity" aria-labelledby="consensus-heading">([\s\S]*?)<\/section>/)?.[1];
  assert.ok(section, "assessment is visible even without a loaded snapshot");
  assert.match(section, /<h2 id="consensus-heading">Consensus authenticity assessment<\/h2>/);
  assert.match(section, /<strong>Consensus unverified\.<\/strong>/);
  assert.match(section, /not a failed consensus check or proof that independent evidence does not exist/);
  assert.match(section, /internal consistency, not validator agreement/);
  assert.match(section, /contiguous predecessors/);
  assert.match(section, /cannot authenticate later ledgers, bridge gaps/);
  assert.match(section, /same export is not an independent anchor/);
  assert.match(section, /contemporaneous quorum sets/);
  assert.match(section, /externalized value binds to the ledger data/);
  assert.match(section, /must not be joined across resets/);
  assert.match(section, /Unanchored ranges remain unverified/);
  assert.match(section, /older-reset-verification-limitations\.md/);
  assert.match(section, /checkpoint-verification\.md/);
});

test("ledger detail links to the assessment without relaxing offline restrictions", () => {
  const html = read("ledger");
  assert.match(html, /href="coverage\.html#consensus-authenticity"/);
  assert.match(html, /connect-src 'none'/);
  assert.match(html, /the browser does not verify their correspondence, independent pins, or consensus authenticity from these index observations alone/);
  assert.match(html, /Original artifact bytes can be checked separately against a supplied independent pin/);
});
