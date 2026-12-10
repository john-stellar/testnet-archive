import assert from "node:assert/strict";
import {readdirSync} from "node:fs";
import {chromium} from "playwright";

const base = "http://127.0.0.1:8765/";
const browser = await chromium.launch();
const routes = readdirSync(new URL("../../web/", import.meta.url)).filter(name => name.endsWith(".html"));
try {
  for (const colorScheme of ["light", "dark"]) {
    for (const width of [320, 1280]) {
      const page = await browser.newPage({viewport:{width, height:800}, colorScheme});
      for (const route of routes) {
        const response = await page.goto(base + route);
        assert.ok(response.ok(), route);
        await page.keyboard.press("Tab");
        assert.equal(await page.evaluate(() => document.activeElement.classList.contains("skip-link")), true, route);
        assert.notEqual(await page.locator(".skip-link").evaluate(el => getComputedStyle(el).outlineStyle), "none");
        await page.keyboard.press("Enter");
        assert.equal(await page.evaluate(() => document.activeElement.id), "main-content", route);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true,
          route + " overflows at " + width + "px (" + colorScheme + ")");
      }
      await page.close();
    }
  }

  const page = await browser.newPage({viewport:{width:320, height:800}});
  await page.goto(base + "search.html");
  const status = page.locator("#search-status");
  assert.equal(await status.evaluate(el => getComputedStyle(el).display === "none"), false);
  assert.equal(await status.getAttribute("role"), "status");
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"ab".repeat(32), source_uri:"s3://example/batch",
    ledgers:[{sequence:2, transaction_hashes:[]}]};
  await page.locator("#indexes").setInputFiles({name:"index.json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify(index))});
  await page.locator("#query").fill("2");
  const submit = page.locator("#search button[type=submit]");
  await submit.focus();
  await page.keyboard.press("Enter");
  await page.locator("#search-output").waitFor({state:"visible"});
  await page.waitForFunction(() => !document.querySelector("#search fieldset").disabled);
  assert.equal(await submit.evaluate(el => document.activeElement === el), true, "focus returns to submit");
  const region = page.getByRole("region", {name:"Matching ledger records"});
  const canonical = status.getByRole("link", {name:"Ledger 2 · Reset 2025-06-18"});
  await page.keyboard.press("Tab");
  assert.equal(await canonical.evaluate(el => document.activeElement === el), true, "canonical ledger link reachable by Tab");
  assert.equal(await canonical.getAttribute("href"), "ledger.html#reset=2025-06-18&ledger=2");
  await page.keyboard.press("Tab");
  assert.equal(await region.evaluate(el => document.activeElement === el), true, "table reachable by Tab");
  await page.keyboard.press("ArrowRight");
  await page.waitForFunction(() => document.activeElement.scrollLeft > 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await page.locator("#query").fill("1");
  await submit.focus();
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelector("#search-status").textContent.includes("Enter a ledger"));
  assert.equal(await submit.evaluate(el => document.activeElement === el), true, "focus returns after error");

  await page.goto(base + "downloads.html");
  await page.locator("#reset-date").fill("2025-06-18");
  await page.locator("#batch-key").fill("FFFFFFFD--2-63.xdr.zst");
  await page.locator("#batch-key").press("Enter");
  await page.locator("#download-result").waitFor({state:"visible"});
  assert.equal(await page.locator("#download-status").textContent(), "Download links ready.");
  await page.close();
} finally {
  await browser.close();
}
console.log("Browser accessibility and responsive layout checks passed.");
