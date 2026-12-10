import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

test("homepage explains reset effects and the preservation purpose with source links", () => {
  const html = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  const section = html.match(/<section[^>]*id="archive-purpose"[^>]*>([\s\S]*?)<\/section>/)?.[1];
  assert.ok(section, "Archive purpose should be visible without JavaScript");
  assert.match(section, /<h2 id="archive-purpose-title">Why archive Testnet history\?<\/h2>/);
  assert.match(section, /reset to the genesis ledger/);
  assert.match(section, /clears accounts, balances, offers, contract state, transactions, and historical data/);
  assert.match(section, /both the reset and the ledger sequence/);
  assert.match(section, /preserve original ledger exports and their provenance across resets/);
  assert.match(section, /does not restore deleted accounts or balances/);
  assert.match(section, /not independent proof of consensus authenticity/);
  assert.match(section, /href="https:\/\/developers\.stellar\.org\/docs\/networks#testnet-and-futurenet-data-reset"/);
  assert.match(section, /href="https:\/\/developers\.stellar\.org\/docs\/data\/indexers\/build-your-own\/galexie\/data-lake-format#the-public-stellar-data-lake"/);
});
