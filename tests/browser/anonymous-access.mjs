import assert from "node:assert/strict";
import {test} from "node:test";
import {chromium} from "playwright";

const base = "http://127.0.0.1:8766/";
const forbidden = new Set(["cookie", "authorization", "proxy-authorization", "x-api-key", "api-key"]);

test("public explorer works in a fresh browser without cookie access or credentials", async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({serviceWorkers:"block"});
    try {
      const violations = [], errors = [];
      await context.addInitScript(() => {
        const deny = () => { throw new DOMException("Cookies unavailable", "SecurityError"); };
        Object.defineProperty(document, "cookie", {get:deny, set:deny});
      });
      await context.route("**/*", async route => {
        const request = route.request();
        const headers = await request.allHeaders();
        if (new URL(request.url()).origin !== new URL(base).origin ||
            Object.keys(headers).some(name => forbidden.has(name.toLowerCase()))) {
          violations.push(new URL(request.url()).pathname);
          return route.abort();
        }
        return route.continue();
      });
      assert.deepEqual(await context.cookies(), []);
      const page = await context.newPage();
      page.on("pageerror", error => errors.push(error.message));
      const open = async path => {
        const response = await page.goto(new URL(path, base).href);
        assert.equal(response.status(), 200, path);
        assert.equal(page.url(), new URL(path, base).href);
        await page.getByRole("main").waitFor({state:"visible"});
      };

      await open("index.html");
      await page.waitForFunction(() => ["ready", "empty"].includes(
        document.getElementById("archived-reset-count").dataset.archiveState));
      assert.equal(await page.evaluate(() => {
        try { void document.cookie; return false; }
        catch (error) { return error.name === "SecurityError"; }
      }), true);

      await open("search.html");
      const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
        artifact_sha256:"ab".repeat(32), source_uri:"s3://example/batch",
        ledgers:[{sequence:2, transaction_hashes:[]}]};
      await page.locator("#indexes").setInputFiles({name:"index.json",
        mimeType:"application/json", buffer:Buffer.from(JSON.stringify(index))});
      await page.locator("#query").fill("2");
      await page.locator("#search button[type=submit]").click();
      await page.locator("#search-output").waitFor({state:"visible"});
      await page.locator("#search-status").getByRole("link", {name:"Ledger 2 · Reset 2025-06-18"}).waitFor();

      await open("downloads.html");
      await page.locator("#reset-date").fill("2025-06-18");
      await page.locator("#batch-key").fill("FFFFFFFD--2-63.xdr.zst");
      await page.getByRole("button", {name:"Create download links"}).click();
      await page.locator("#download-result").waitFor({state:"visible"});
      assert.equal(await page.locator("#source-download").getAttribute("href"),
        "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/2025-06-18/FFFFFFFD--2-63.xdr.zst");
      assert.deepEqual(await context.cookies(), [], "No cookies created");
      assert.deepEqual(violations, [], "No external or credential-bearing requests");
      assert.deepEqual(errors, [], "No uncaught browser errors");
    } finally {
      await context.close();
    }
  } finally {
    await browser.close();
  }
});
