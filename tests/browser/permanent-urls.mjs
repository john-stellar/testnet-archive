import assert from "node:assert/strict";
import {test} from "node:test";
import {chromium} from "playwright";

// Pinned examples, independent of the current URL builders. These identify
// lookup scopes, not a promise that the corresponding archive data exists.
const base = process.env.PERMANENT_URL_ORIGIN || "http://127.0.0.1:8766";
assert.ok(["http://127.0.0.1:8766", "https://testnet.wooten.link",
  "https://testnet-archive-web.vercel.app"].includes(base));
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const encodedKey = "FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst";

function cases(reset) {
  const scope = "#reset=" + reset;
  const transaction = scope + "&ledger=2&hash=" + hash;
  const suffix = " · Reset " + reset;
  return [
    ["ledger.html" + scope + "&ledger=2", "Ledger 2" + suffix],
    ["transaction.html" + transaction, "Transaction " + hash + suffix],
    ["operation.html" + transaction + "&position=0&operation=1", "Operation 1" + suffix],
    ["contract-event.html" + transaction + "&position=0&event=1", "Contract event 1" + suffix],
    ["account.html" + scope + "&account=" + account, "Account " + account + suffix],
    ["account.html" + scope + "&account=" + muxed, "Account " + muxed + suffix],
    ["contract.html" + scope + "&contract=" + contract, "Contract " + contract + suffix],
    ["asset.html" + scope + "&type=native", "Native XLM" + suffix, {"#asset-type":"native"}],
    ["asset.html" + scope + "&type=credit&code=XLM&issuer=" + account,
      "XLM:" + account + suffix, {"#asset-type":"credit", "#asset-code":"XLM", "#asset-issuer":account}],
    ["asset.html" + scope + "&type=pool&id=" + hash, "Liquidity-pool shares" + suffix,
      {"#asset-type":"pool", "#asset-id":hash}],
    ["asset.html" + scope + "&type=contract&id=" + contract, "Contract-associated asset" + suffix,
      {"#asset-type":"contract", "#asset-id":contract}],
    ["artifact.html" + scope + "&sha256=" + hash, "SHA-256 " + hash + suffix],
    ["provenance.html" + scope + "&key=" + encodedKey + "&digest=" + hash,
      "Source provenance" + suffix, {}, [reset, key, hash]],
    ["verification.html" + scope + "&ledger=2&type=checkpoint&digest=" + hash,
      "Verification evidence · Ledger 2", {}, [reset, "2", "checkpoint", hash]],
    ["downloads.html?reset=" + reset + "&key=" + encodedKey, "Historical downloads",
      {"#reset-date":reset, "#batch-key":key, "#share-url":base + "/downloads.html?reset=" + reset + "&key=" + encodedKey}]
  ];
}

test("permanent historical URLs resolve directly and survive reload on " + base, async t => {
  const browser = await chromium.launch();
  try {
    for (const reset of ["2025-06-18", "2025-08-14"]) {
      for (const [path, heading, fields = {}, evidence = []] of cases(reset)) {
        await t.test(path, async () => {
          const context = await browser.newContext({serviceWorkers:"block"});
          try {
            const page = await context.newPage();
            const errors = [];
            page.on("pageerror", error => errors.push(error.message));
            const url = base + "/" + path;
            const verify = async response => {
              assert.equal(response?.status(), 200, "HTTP document must resolve");
              assert.equal(page.url(), url, "Exact historical URL must survive navigation");
              await page.waitForFunction(expected => document.querySelector("h1")?.textContent === expected,
                heading, {timeout:10000});
              if (path.startsWith("downloads.html")) {
                await page.locator("#download-result").waitFor({state:"visible", timeout:10000});
                assert.equal(await page.locator("#retained-download").getAttribute("href"),
                  base + "/api/download?reset=" + reset + "&key=" + encodedKey);
              }
              for (const [selector, expected] of Object.entries(fields)) {
                assert.equal(await page.locator(selector).inputValue(), expected, selector);
              }
              if (evidence.length) {
                const values = await page.locator("#detail-fields dd").allTextContents();
                assert.deepEqual(values.slice(0, evidence.length), evidence);
              }
              assert.deepEqual(errors, [], "No uncaught browser errors");
            };
            await verify(await page.goto(url, {waitUntil:"load", timeout:15000}));
            await verify(await page.reload({waitUntil:"load", timeout:15000}));
          } finally {
            await context.close();
          }
        });
      }
    }
  } finally {
    await browser.close();
  }
});
