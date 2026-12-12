import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";

test("dedicated archive destinations are linked and retain scoped network restrictions", () => {
  const sections = ["ledgers", "transactions", "accounts", "assets", "contracts", "resets", "downloads"];
  const read = name => readFileSync(new URL("../web/" + name + ".html", import.meta.url), "utf8");
  for (const name of ["index", "search", "local", "coverage", ...sections]) {
    const html = read(name);
    assert.match(html, /<nav class="site-nav" aria-label="Primary">/);
    for (const section of sections) assert.ok(html.includes('href="' + section + '.html"'), name + " links to " + section);
    assert.match(html, ["index", "coverage", "resets", "contracts", "search"].includes(name) ? /connect-src 'self';/ :
      name === "downloads" ? /connect-src https:\/\/aws-public-blockchain\.s3\.amazonaws\.com;/ : /connect-src 'none'/);
    assert.ok(html.includes('href="' + name + '.html" aria-current="page"'));
  }
  for (const [name, label, pattern] of [
    ["ledgers", "Ledger sequence", "[0-9]{1,10}"],
    ["transactions", "Transaction hash", "[A-Fa-f0-9]{64}"],
  ]) {
    const html = read(name);
    assert.match(html, /src="search\/page\.mjs"/);
    assert.ok(html.includes('<label for="query">' + label + '</label>'));
    assert.ok(html.includes('pattern="' + pattern + '"'));
    assert.match(html, /id="search-rows"/);
  }
  for (const name of ["accounts", "assets"]) {
    assert.match(read(name), /index unavailable/);
    assert.match(read(name), /not a zero-result search/);
  }
  assert.match(read("contracts"), /src="contract\/activity-page\.mjs"/);
  assert.match(read("contracts"), /id="contract-rows"/);
  assert.match(read("contracts"), /Search a published contract by address, or open your own archive ZIP or indexes offline/);
  assert.match(read("contracts"), /href="contract\.html"/);
  assert.match(read("accounts"), /href="account\.html"/);
  assert.match(read("assets"), /href="asset\.html"/);
  const asset = read("asset");
  assert.match(asset, /src="asset\/detail-page\.mjs"/);
  assert.match(asset, /connect-src 'none'/);
  assert.match(asset, /id="asset-fields"/);
  for (const section of sections) assert.ok(asset.includes('href="' + section + '.html"'), "asset links to " + section);
  const account = read("account");
  assert.match(account, /src="account\/detail-page\.mjs"/);
  assert.match(account, /connect-src 'none'/);
  assert.match(account, /id="account-rows"/);
  for (const section of sections) assert.ok(account.includes('href="' + section + '.html"'), "account links to " + section);
  const contract = read("contract");
  assert.match(contract, /src="contract\/detail-page\.mjs"/);
  assert.match(contract, /connect-src 'self';/);
  assert.match(contract, /id="contract-rows"/);
  assert.match(read("resets"), /not imported resets or proof of complete coverage/);
  assert.match(read("downloads"), /src="download-page\.mjs"/);
});

import { importedResetDates, showImportedResets } from "../web/reset-page.mjs";

test("reset page distinguishes imported dates, empty catalog, and unavailable catalog", async () => {
  const catalog = {schema: "stellar-testnet-archive-catalog-v1", resets: ["2025-12-18", "2025-06-18", "2025-12-18"]};
  assert.deepEqual(importedResetDates(catalog), ["2025-06-18", "2025-12-18"]);
  assert.throws(() => importedResetDates({...catalog, resets: ["bad"]}));
  const status = {textContent: ""};
  const list = {textContent: "", replaceChildren(...nodes) { this.nodes = nodes; }};
  const createItem = date => ({textContent: date});
  const load = data => async () => ({ok: true, json: async () => data});
  await showImportedResets(status, list, load(catalog), createItem);
  assert.deepEqual(list.nodes.map(node => node.textContent), ["2025-06-18", "2025-12-18"]);
  await showImportedResets(status, list, load({...catalog, resets: []}), createItem);
  assert.equal(list.nodes.length, 0);
  assert.match(status.textContent, /No imported resets/);
  await showImportedResets(status, list, async () => ({ok: false}), createItem);
  assert.equal(list.nodes.length, 0);
  assert.match(status.textContent, /unavailable/i);
});
