import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile, readdir} from "node:fs/promises";
import {after, before, test} from "node:test";
import {chromium} from "playwright";

const base = "http://127.0.0.1:8766/";
let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { await browser?.close(); });

async function withPage(action, viewport = {width:1280, height:800}) {
  const context = await browser.newContext({viewport, acceptDownloads:true});
  const external = [], errors = [];
  await context.route("**/*", route => {
    if (new URL(route.request().url()).origin === new URL(base).origin) return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  const page = await context.newPage();
  page.on("pageerror", error => errors.push(error.message));
  try {
    await action(page);
    assert.deepEqual(external, [], "No external requests during local workflows");
    assert.deepEqual(errors, [], "No uncaught browser exceptions");
  } finally {
    await context.close();
  }
}

async function open(page, path) {
  const response = await page.goto(new URL(path, base).href);
  assert.ok(response?.ok(), path);
}


test("copy permanent links before loading local indexes", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32);
  await withPage(async page => {
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    const href = "ledger.html#reset=" + reset + "&ledger=2";
    await open(page, "ledger.html?cursor=temporary#reset=" + reset + "&ledger=2");
    const controls = page.locator("#permanent-record-link");
    await controls.getByRole("button", {name:"Copy permanent link"}).click();
    await controls.getByText("Permanent link copied.", {exact:true}).waitFor();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), new URL(href, base).href);
    assert.equal(await controls.getByRole("link", {name:"Open permanent link"}).getAttribute("href"), new URL(href, base).href);
    await open(page, "transaction.html#reset=" + reset + "&ledger=3&hash=" + hash.toUpperCase());
    await controls.getByRole("button", {name:"Copy permanent link"}).click();
    await controls.getByText("Permanent link copied.", {exact:true}).waitFor();
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()),
      new URL("transaction.html#reset=" + reset + "&ledger=3&hash=" + hash, base).href);
    await open(page, "ledger.html#invalid");
    assert.equal(await controls.getByRole("button", {name:"Copy permanent link"}).count(), 0);
  });
});

test("download a reset-qualified transaction JSON record locally", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32), sibling = "cd".repeat(32);
  const index = (source, date, details) => ({schema:"stellar-testnet-search-v1", reset_date:date,
    artifact_sha256:sibling, source_uri:"s3://example/" + source,
    ledgers:[{sequence:2, transaction_hashes:[hash], ...details}]});
  const files = [
    index("current", reset, {transaction_operations:{[hash]:["PAYMENT","CREATE_ACCOUNT","PAYMENT"]},
      transaction_fees:[{fee_bid_stroops:"9223372036854775807",fee_charged_stroops:"0"}]}),
    index("legacy", reset, {}), index("other", "2025-08-14", {})
  ].map((value,i) => ({name:i + ".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(value))}));
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#search-reset").fill(reset);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows").getByRole("button", {name:new RegExp("^" + hash)}).first().click();
    const panel = page.locator('section[aria-labelledby="related-record-heading"]');
    const button = panel.getByRole("button", {name:"Download transaction record (JSON)",exact:true});
    await button.focus();
    const [download] = await Promise.all([page.waitForEvent("download"),page.keyboard.press("Enter")]);
    assert.equal(download.suggestedFilename(), "transaction-" + reset + "-2-" + hash + ".json");
    const record = JSON.parse(await readFile(await download.path(),"utf8"));
    assert.equal(record.schema,"stellar-testnet-transaction-record-v1");
    assert.equal(record.reset_date,reset);
    assert.equal(record.transaction_hash,hash);
    assert.equal(record.verification,"not_checked");
    assert.equal(record.observations.length,2);
    assert.deepEqual(record.observations[0].operations,["PAYMENT","CREATE_ACCOUNT","PAYMENT"]);
    assert.equal(record.observations[0].fee_bid_stroops,"9223372036854775807");
    assert.equal(record.observations[0].fee_charged_stroops,"0");
    assert.equal(record.observations[1].operations,null);
    await panel.getByRole("button",{name:/Containing ledger 2/}).click();
    assert.equal(await button.count(),0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});


test("operation explorer pages through reset-qualified submitted operations offline", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32);
  const index = (date,source,operations) => ({schema:"stellar-testnet-search-v1",
    reset_date:date, artifact_sha256:"cd".repeat(32), source_uri:source,
    ledgers:[{sequence:2,transaction_hashes:[hash],
      ...(operations === null ? {} : {transaction_operations:{[hash]:operations}})}]});
  const files = [index(reset,"first",Array(51).fill("PAYMENT")),
    index(reset,"overlap",["CREATE_ACCOUNT"]),index(reset,"legacy",null),
    index("2025-08-14","new",["INFLATION"])].map((data,i) => {
      if (i === 3) data.ledgers[0].protocol_version = 12;
      return data;
    }).map((data,i) =>
    ({name:i+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(data))}));
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#operation-reset").fill(reset);
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),50);
    assert.deepEqual((await rows.first().locator("td").allTextContents()).slice(0,7),
      [reset,"2",hash,"0","0","PAYMENT","first"]);
    assert.equal(await rows.last().locator("td").nth(4).textContent(),"49");
    const previous = page.getByRole("button",{name:"Previous page"});
    const next = page.getByRole("button",{name:"Next page"});
    assert.equal(await previous.isDisabled(),true);
    await next.focus();
    await page.keyboard.press("Enter");
    assert.equal(await rows.count(),2);
    assert.equal(await rows.first().locator("td").nth(4).textContent(),"50");
    assert.equal(await rows.last().locator("td").nth(5).textContent(),"CREATE_ACCOUNT");
    assert.equal(await next.isDisabled(),true);
    await previous.click();
    assert.equal(await rows.count(),50);
    await page.locator("#operation-reset").fill("2025-08-14");
    assert.equal(await page.locator("#operation-output").isHidden(),true);
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    assert.equal(await rows.count(),1);
    assert.equal(await rows.first().locator("td").nth(5).textContent(),"INFLATION");
    assert.match(await rows.first().locator("td").nth(8).textContent(), /Classic #9 · header protocol 12 · retired at 12/);
    const operationLink = rows.first().locator("td").nth(4).getByRole("link");
    assert.equal(await operationLink.getAttribute("href"),
      "operation.html#reset=2025-08-14&ledger=2&hash=" + hash + "&position=0&operation=0");
    await operationLink.click();
    await page.waitForLoadState("load");
    await page.locator("#operation-indexes").setInputFiles(files);
    await page.getByRole("button",{name:"Load operation details"}).focus();
    await page.keyboard.press("Enter");
    await page.locator("#operation-detail").waitFor({state:"visible"});
    assert.match(await page.locator("#operation-observations").textContent(), /INFLATION/);
    assert.equal(await page.locator("#operation-observations").getByRole("heading",{name:/Index observation/}).count(),1);
    assert.equal(await page.locator("#operation-actions").getByRole("link",{name:/Containing transaction/}).getAttribute("href"),
      "transaction.html#reset=2025-08-14&ledger=2&hash=" + hash);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("primary navigation reaches real documents with accessible landmarks and current-page indication", async () => {
  for (const width of [375, 1280]) {
    await withPage(async page => {
      await open(page, "index.html");
      const nav = page.getByRole("navigation", {name:"Primary", exact:true});
      const routes = await nav.getByRole("link").evaluateAll(links => links.map(link => ({
        href:link.href, name:link.textContent.trim()
      })));
      for (const required of ["index.html", "search.html", "downloads.html", "local.html", "status.html"]) {
        assert.ok(routes.some(route => new URL(route.href).pathname.endsWith("/" + required)), required);
      }
      for (const {href, name} of routes) {
        assert.equal(new URL(href).origin, new URL(base).origin);
        assert.ok(name, "Navigation link has a name");
        // Start on a different document so a same-URL reload cannot race the assertions.
        await open(page, href === new URL("index.html", base).href ? "local.html" : "index.html");
        const link = nav.getByRole("link", {name, exact:true});
        await link.focus();
        await Promise.all([
          page.waitForURL(href, {waitUntil:"load"}),
          page.keyboard.press("Enter")
        ]);
        await page.getByRole("main").waitFor({state:"visible"});
        assert.equal(await page.getByRole("main").count(), 1, href);
        assert.equal(await page.getByRole("heading", {level:1}).count(), 1, href);
        assert.ok((await page.title()).trim(), href);
        assert.equal(await page.locator("html").getAttribute("lang"), "en", href);
        const current = nav.locator('[aria-current="page"]');
        assert.equal(await current.count(), 1, href);
        assert.equal(await current.evaluate(el => el.href), href);
        await page.reload({waitUntil:"load"});
        await page.keyboard.press("Tab");
        assert.equal(await page.evaluate(() => document.activeElement.matches(".skip-link")), true, href);
        await page.keyboard.press("Enter");
        assert.equal(await page.evaluate(() => document.activeElement.id), "main-content", href);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), href);
      }
    }, {width,height:800});
  }
});

test("a reset-qualified download reference opens and round-trips without fetching the export", async () => {
  await withPage(async page => {
    await open(page, "downloads.html");
    await page.getByLabel("Testnet reset date", {exact:true}).fill("2025-06-18");
    const key = page.getByLabel("Relative batch key (including partition if present)", {exact:true});
    await key.fill("FFFFFFFD--2-63.xdr.zst");
    await page.getByRole("button", {name:"Create download links"}).click();
    await page.locator("#download-result").waitFor({state:"visible"});
    const source = await page.getByRole("link", {name:"Download original compressed XDR from public data lake"}).getAttribute("href");
    assert.equal(source, "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/2025-06-18/FFFFFFFD--2-63.xdr.zst");
    const share = await page.getByLabel("Shareable reference URL").inputValue();
    const url = new URL(share);
    assert.equal(url.searchParams.get("reset"), "2025-06-18");
    assert.equal(url.searchParams.get("key"), "FFFFFFFD--2-63.xdr.zst");
    await page.getByRole("link", {name:"Permanent reference to this batch"}).click();
    await page.waitForURL(share);
    await page.locator("#download-result").waitFor({state:"visible"});
    assert.equal(await key.inputValue(), "FFFFFFFD--2-63.xdr.zst");
    await key.fill("../invalid");
    await page.getByRole("button", {name:"Create download links"}).click();
    await page.waitForFunction(() => document.querySelector("#download-status").textContent.trim().length > 0);
    assert.equal(await page.locator("#download-result").isVisible(), false);
    assert.equal(await page.locator("#download-status").getAttribute("role"), "status");
    assert.equal(await page.locator("#source-download").getAttribute("href"), null);
  });
});

test("published historical download URL still opens with a partitioned legacy suffix", async () => {
  await withPage(async page => {
    const old = "downloads.html?reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zstd";
    await open(page, old);
    await page.locator("#download-result").waitFor({state:"visible"});
    assert.equal(await page.getByLabel("Testnet reset date", {exact:true}).inputValue(), "2025-06-18");
    assert.equal(await page.getByLabel("Relative batch key (including partition if present)").inputValue(),
      "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zstd");
    assert.equal(await page.locator("#source-download").getAttribute("href"),
      "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/" +
      "2025-06-18/FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zstd");
    assert.equal(new URL(await page.getByLabel("Shareable reference URL").inputValue()).pathname,
      "/downloads.html");
  });
});

test("local manifest capture, download, and verification work with labeled controls and no upload", async () => {
  await withPage(async page => {
    await open(page, "local.html");
    const fixture = {name:"example.xdr.zst", mimeType:"application/octet-stream", buffer:Buffer.from("archive regression fixture")};
    const digest = createHash("sha256").update(fixture.buffer).digest("hex");
    const capture = page.locator("#capture");
    await capture.getByLabel("Ledger export", {exact:true}).setInputFiles(fixture);
    await capture.getByLabel("Testnet reset date", {exact:true}).fill("2025-06-18");
    await capture.getByLabel("Original source URI").fill("s3://example/batch");
    await capture.getByLabel("First ledger").fill("2");
    await capture.getByLabel("Last ledger").fill("63");
    await capture.getByRole("button", {name:"Create manifest"}).click();
    await page.locator("#capture-output").waitFor({state:"visible"});
    assert.equal(await page.getByLabel("Artifact SHA-256", {exact:true}).inputValue(), digest);
    const downloaded = page.waitForEvent("download");
    await page.getByRole("button", {name:"Download JSON manifest"}).click();
    const download = await downloaded;
    const bytes = await readFile(await download.path());
    const manifest = JSON.parse(bytes.toString("utf8"));
    assert.equal(manifest.artifact_sha256, digest);
    assert.deepEqual(manifest.ledger_range, {first:2,last:63});

    const verify = page.locator("#verify");
    await verify.getByLabel("Ledger export", {exact:true}).setInputFiles(fixture);
    await verify.getByLabel("Saved JSON manifest").setInputFiles({name:download.suggestedFilename(),mimeType:"application/json",buffer:bytes});
    await verify.getByRole("button", {name:"Verify backup"}).click();
    await page.locator("#verify-output").waitFor({state:"visible"});
    assert.match(await page.locator("#verify-status").textContent(), /matches its manifest/);
    assert.equal(await page.locator("#verify-status").getAttribute("role"), "status");
    const reportEvent = page.waitForEvent("download");
    await page.getByRole("button", {name:"Download verification report", exact:true}).click();
    const report = await readFile(await (await reportEvent).path());
    assert.match(JSON.parse(report.toString()).scope, /no XDR decoding/);
    const provenance = JSON.parse(report.toString()).verification_provenance;
    assert.equal(provenance.algorithm, "sha256-manifest-byte-integrity-v1");
    assert.equal(provenance.verifier_version, "1");
    assert.match(await page.locator("#details").textContent(), /Verification algorithm.*sha256-manifest-byte-integrity-v1/);
    assert.match(await page.locator("#details").textContent(), /Verifier version.*1/);
    const evidenceEvent = page.waitForEvent("download");
    await page.getByRole("button", {name:"Download byte-verification evidence ZIP"}).click();
    const evidence = await evidenceEvent;
    assert.equal(evidence.suggestedFilename(), "byte-verification-evidence.zip");
    const zip = await readFile(await evidence.path());
    let offset = 0;
    for (const [name, expected] of [["artifact.bin", fixture.buffer],
      ["manifest.backref.json", bytes], ["verification.json", report]]) {
      assert.equal(zip.readUInt32LE(offset), 0x04034b50);
      const size = zip.readUInt32LE(offset + 18), length = zip.readUInt16LE(offset + 26);
      assert.equal(zip.subarray(offset + 30, offset + 30 + length).toString(), name);
      offset += 30 + length;
      assert.deepEqual(zip.subarray(offset, offset + size), expected);
      offset += size;
    }
    await verify.getByLabel("Ledger export", {exact:true}).setInputFiles({...fixture,buffer:Buffer.from("changed")});
    assert.equal(await page.getByRole("button", {name:"Download byte-verification evidence ZIP"}).isVisible(), false);
    await verify.getByRole("button", {name:"Verify backup"}).click();
    await page.waitForFunction(() => document.querySelector("#verify-status").classList.contains("error"));
    assert.equal(await page.locator("#verify-output").isVisible(), false);
  });
});

test("global search hands off every identifier and finds reset-qualified local matches", async () => {
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const hash = "ab".repeat(32);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/batch",
    ledgers:[{sequence:2, transaction_hashes:[hash], account_addresses:[account], contract_addresses:[contract]}]};
  await withPage(async page => {
    for (const identifier of ["2", hash, account, contract]) {
      await open(page, "index.html");
      await page.getByLabel("Search the archive", {exact:true}).fill(identifier);
      await Promise.all([
        page.waitForURL(url => url.pathname.endsWith("/search.html") && url.hash === "#q=" + identifier),
        page.locator("[data-global-search] button").click()
      ]);
      assert.equal(await page.locator("#query").inputValue(), identifier);
      await page.locator("#indexes").setInputFiles({name:"index.json", mimeType:"application/json",
        buffer:Buffer.from(JSON.stringify(index))});
      await page.locator("#search button[type=submit]").click();
      await page.locator("#search-output").waitFor({state:"visible"});
      assert.match(await page.locator("#search-rows").textContent(), /2025-06-18/);
      assert.match(await page.locator("#search-rows").textContent(), new RegExp(identifier));
    }
  }, {width:375,height:800});
});

test("historical ledger browsing paginates selected indexes and preserves reset-qualified navigation", async () => {
  const fixture = (reset, first, last) => ({name:reset + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({schema:"stellar-testnet-search-v1", reset_date:reset,
      artifact_sha256:"ab".repeat(32), source_uri:"s3://example/" + reset,
      ledgers:Array.from({length:last-first+1}, (_, i) => ({sequence:first+i, transaction_hashes:[],
        ...(reset === "2025-12-18" ? {close_time:86400 + i} : {})}))}))});
  await withPage(async page => {
    await open(page, "ledgers.html");
    const files = page.locator("#indexes");
    const browse = page.getByRole("button", {name:"Browse historical ledgers"});
    const previous = page.getByRole("button", {name:"Previous page"});
    const next = page.getByRole("button", {name:"Next page"});
    const rows = page.locator("#search-rows tr");
    await files.setInputFiles([fixture("2025-06-18", 2, 5), fixture("2025-12-18", 2, 52)]);
    await browse.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 50);
    assert.match(await rows.first().textContent(), /2025-12-18/);
    assert.equal(await rows.first().locator("td").nth(1).textContent(), "52");
    assert.equal(await rows.first().locator("td").nth(2).textContent(), "1970-01-02T00:00:50.000Z");
    assert.equal(await previous.isDisabled(), true);
    await next.click();
    assert.equal(await rows.count(), 5);
    assert.equal(await rows.first().locator("td").nth(1).textContent(), "2");
    assert.equal(await rows.first().locator("td").nth(2).textContent(), "1970-01-02T00:00:00.000Z");
    assert.equal(await rows.last().locator("td").nth(2).textContent(), "Unknown");
    assert.match(await rows.last().textContent(), /2025-06-18/);
    assert.equal(await next.isDisabled(), true);
    assert.match(await page.locator("#search-status").textContent(), /End of selected history/);
    await rows.last().getByRole("button").click();
    assert.match(await page.locator("#related-record-heading").textContent(), /Ledger 2 · Reset 2025-06-18/);
    await previous.click();
    assert.equal(await rows.count(), 50);
    assert.equal(await rows.first().locator("td").nth(1).textContent(), "52");
    await page.locator("#query").fill("2");
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 2);
    assert.equal(await rows.last().locator("td").nth(2).textContent(), "1970-01-02T00:00:00.000Z");
    await rows.last().getByRole("button").click();
    assert.match(await page.locator("#search-output").textContent(), /Ledger close time \(UTC\)1970-01-02T00:00:00\.000Z/);
    assert.equal(await next.isVisible(), false);
    await files.setInputFiles(fixture("2025-06-18", 2, 2));
    assert.equal(await page.locator("#search-output").isVisible(), false);
    await browse.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 1);
    assert.equal(await next.isDisabled(), true);
  }, {width:375,height:800});
});

test("individual ledger detail links reopen a reset-qualified ledger without uploading indexes", async () => {
  const hash = "ab".repeat(32);
  const fixture = (reset, source, ledgers) => ({name:source + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({schema:"stellar-testnet-search-v1", reset_date:reset,
      artifact_sha256:"cd".repeat(32), source_uri:"s3://example/" + source,
      ledgers:ledgers.map(([sequence, transaction_hashes]) => ({sequence, transaction_hashes,
        ...(source === "first" ? {close_time:86400 + sequence} : {})}))}))});
  const files = [fixture("2025-06-18", "first", [[2, []], [3, [hash]]]),
    fixture("2025-06-18", "overlap", [[3, []]]),
    fixture("2025-12-18", "other-reset", [[3, []], [4, []]])];
  await withPage(async page => {
    await open(page, "ledgers.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#query").fill("3");
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:"3 in reset 2025-06-18"}).click();
    const detailLink = page.getByRole("link", {name:"Open ledger detail page"});
    assert.equal(await detailLink.getAttribute("href"), "ledger.html#reset=2025-06-18&ledger=3");
    assert.equal(await page.getByText("Next ledger 4: missing from the selected indexes for this reset.", {exact:true}).isVisible(), true);
    await Promise.all([
      page.waitForURL("**/ledger.html#reset=2025-06-18&ledger=3"),
      detailLink.click()
    ]);
    await page.getByText("Select local search indexes to load this ledger.",{exact:true}).waitFor({state:"visible"});
    const title = page.getByRole("heading", {level:1});
    assert.equal(await title.textContent(), "Ledger 3 · Reset 2025-06-18");
    assert.match(await page.locator("#ledger-status").textContent(), /Select local/);
    const input = page.locator("#ledger-indexes");
    const load = page.getByRole("button", {name:"Load ledger details"});
    await input.setInputFiles(files);
    await load.click();
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    const observations = page.locator("#ledger-observations");
    assert.equal(await observations.locator("section").count(), 2);
    assert.match(await observations.textContent(), new RegExp(hash));
    assert.doesNotMatch(await observations.textContent(), /other-reset/);
    assert.match(await observations.textContent(), /1970-01-02T00:00:03.000Z/);
    assert.match(await observations.textContent(), /Unavailable — regenerate index/);
    assert.equal(await page.getByRole("link", {name:"Next ledger 4"}).count(), 0);
    assert.equal(await page.locator("#ledger-adjacent").getByText("Next ledger 4: missing from the selected indexes for this reset.", {exact:true}).isVisible(), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.getByRole("link", {name:"Previous ledger 2"}).click();
    await page.waitForFunction(() => document.querySelector("#ledger-title").textContent.startsWith("Ledger 2"));
    assert.equal(await observations.locator("section").count(), 1);
    assert.match(await observations.textContent(), /No transactions/);
    assert.equal(await page.locator("#ledger-adjacent").getByText("Previous ledger: outside the supported ledger sequence range.", {exact:true}).isVisible(), true);
    assert.equal(await page.locator("#ledger-adjacent").getByText(/missing from the selected indexes/).count(), 0);
    await page.getByRole("link", {name:"Next ledger 3"}).click();
    await page.waitForFunction(() => document.querySelector("#ledger-observations").children.length === 2);
    await input.setInputFiles(files[2]);
    assert.equal(await page.locator("#ledger-detail").isVisible(), false);
    assert.equal(await page.locator("#ledger-adjacent").locator("span").count(), 0);
    await load.click();
    await page.waitForFunction(() => document.querySelector("#ledger-status").textContent === "Published import coverage is unavailable. This ledger cannot be classified as not yet imported or absent from the archive. No ledger evidence was found in the selected indexes.");
    assert.equal(await page.locator("#ledger-detail").isVisible(), false);
    await page.evaluate(() => { location.hash = "reset=2025-06-18&ledger=1"; });
    await page.waitForFunction(() => document.querySelector("#ledger-status").textContent.includes("Invalid"));
    assert.equal(await page.locator("#ledger-detail").isVisible(), false);
  }, {width:375,height:800});
});

test("ledger details display header commitments and activity counts and identify legacy omissions", async () => {
  const set = "12".repeat(32), result = "34".repeat(32);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"ab".repeat(32), source_uri:"s3://example/current",
    ledgers:[{sequence:2, transaction_hashes:["ab".repeat(32), "cd".repeat(32), "ef".repeat(32)],
      tx_set_hash:set, tx_set_result_hash:result, successful_transaction_count:2, failed_transaction_count:1,
      base_fee:100, base_reserve:5000000, max_tx_set_size:0, operation_count:3, event_count:0}]};
  const legacy = {...index, source_uri:"s3://example/legacy",
    ledgers:[{sequence:2, transaction_hashes:[]}]};
  const fixture = (name, data) => ({name, mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "ledgers.html");
    await page.locator("#indexes").setInputFiles([
      fixture("current.json", index), fixture("legacy.json", legacy)
    ]);
    await page.getByRole("button", {name:"Browse historical ledgers"}).click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button").click();
    async function checkCommitments(details) {
      assert.equal(await details.count(), 2);
      const observations = await details.allTextContents();
      assert.ok(observations.some(text => text.includes("Transaction-set hash" + set) &&
        text.includes("Transaction-result set hash" + result) &&
        text.includes("Base fee (stroops)100") && text.includes("Base reserve (stroops)5000000") &&
        text.includes("Maximum transaction-set size (header limit)0")));
      assert.ok(observations.some(text => text.includes("Transaction-set hashUnavailable in this index") &&
        text.includes("Transaction-result set hashUnavailable in this index") &&
        text.includes("Base fee (stroops)Unavailable in this index") &&
        text.includes("Base reserve (stroops)Unavailable in this index") &&
        text.includes("Maximum transaction-set size (header limit)Unavailable in this index")));
      assert.ok(observations.some(text => text.includes("Operation count3") &&
        text.includes("Recorded event count (excluding diagnostics)0")));
      assert.ok(observations.some(text => text.includes("Operation countUnavailable in this index") &&
        text.includes("Recorded event count (excluding diagnostics)Unavailable in this index")));
      assert.ok(observations.some(text => text.includes("Successful transaction count2") &&
        text.includes("Failed transaction count1")));
      assert.ok(observations.some(text => text.includes("Successful transaction countUnavailable in this index") &&
        text.includes("Failed transaction countUnavailable in this index")));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    await checkCommitments(page.locator('section[aria-labelledby="related-record-heading"] dl'));
    await page.getByRole("link", {name:"Open ledger detail page"}).click();
    await page.getByText("Select local search indexes to load this ledger.",{exact:true}).waitFor({state:"visible"});
    await page.locator("#ledger-indexes").setInputFiles([
      fixture("current.json", index), fixture("legacy.json", legacy)
    ]);
    // The offline form renders in place; wait for the result instead of a navigation.
    await page.getByRole("button", {name:"Load ledger details"}).click({noWaitAfter:true});
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    await checkCommitments(page.locator("#ledger-observations dl"));
    const reference = await page.evaluate(() => location.hash);
    await page.getByRole("link", {name:"Skip to main content"}).focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.evaluate(() => document.activeElement.id), "main-content");
    assert.equal(await page.evaluate(() => location.hash), reference);
    assert.equal(await page.locator("#ledger-detail").isVisible(), true);
    await checkCommitments(page.locator("#ledger-observations dl"));
  }, {width:375,height:800});
});

test("transaction detail pages retain reset and ledger identity without uploading local indexes", async () => {
  const hash = "ab".repeat(32), other = "cd".repeat(32);
  const fixture = (reset, source, sequence, hashes) => ({
    name:source + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({schema:"stellar-testnet-search-v1", reset_date:reset,
      artifact_sha256:"ef".repeat(32), source_uri:"s3://example/" + source,
      ledgers:[{sequence, transaction_hashes:hashes}]}))
  });
  const files = [
    fixture("2025-06-18", "first", 3, [hash]),
    fixture("2025-06-18", "second", 3, [hash.toUpperCase()]),
    fixture("2025-06-18", "wrong-ledger", 4, [hash]),
    fixture("2025-12-18", "wrong-reset", 3, [hash]),
    fixture("2025-06-18", "wrong-hash", 3, [other])
  ];
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.getByRole("button", {name:hash + " in reset 2025-06-18, ledger 3", exact:true}).first().click();
    const reference = "transaction.html#reset=2025-06-18&ledger=3&hash=" + hash;
    const link = page.getByRole("link", {name:"Open transaction detail page"});
    assert.equal(await link.getAttribute("href"), reference);
    await link.click();
    await page.waitForURL("**/" + reference);
    const status = page.locator("#transaction-status"), detail = page.locator("#transaction-detail");
    assert.match(await status.textContent(), /Select local/);
    const input = page.locator("#transaction-indexes");
    const load = page.getByRole("button", {name:"Load transaction details"});
    await input.setInputFiles(files);
    await load.click();
    await detail.waitFor({state:"visible"});
    const observations = page.locator("#transaction-observations");
    assert.equal(await observations.locator("section").count(), 2);
    assert.match(await observations.textContent(), /first/);
    assert.match(await observations.textContent(), /second/);
    assert.doesNotMatch(await observations.textContent(), /wrong-/);
    assert.match(await observations.textContent(), /Not checked/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.getByRole("link", {name:"Skip to main content"}).focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.evaluate(() => document.activeElement.id), "main-content");
    assert.ok(page.url().endsWith(reference));
    await input.setInputFiles(files[3]);
    assert.equal(await detail.isVisible(), false);
    await load.click();
    await page.waitForFunction(() => document.querySelector("#transaction-status").textContent === "Published import coverage is unavailable. This transaction cannot be classified as not yet imported or absent from the archive.");
    assert.equal(await detail.isVisible(), false);
    await page.evaluate(() => { location.hash = "reset=2025-06-18&ledger=1&hash=" + "ab".repeat(32); });
    await page.waitForFunction(() => document.querySelector("#transaction-status").textContent.includes("Invalid"));
    await open(page, "ledger.html#reset=2025-06-18&ledger=3");
    await page.locator("#ledger-indexes").setInputFiles(files[0]);
    await page.getByRole("button", {name:"Load ledger details"}).click();
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    assert.equal(await page.getByRole("link", {name:hash, exact:true}).getAttribute("href"), reference);
  }, {width:375,height:800});
});

test("transaction explorer shows source-specific memos and preconditions offline", async () => {
  const hash = "ab".repeat(32);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/current",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_memo_preconditions:{
      [hash]:{memo_xdr:"00000001000000063c613ee280ae0000", preconditions_xdr:"0000000100000000000000050000000000000000"}
    }}]};
  const legacy = {...index, source_uri:"s3://example/legacy",
    ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const fixture = (name, data) => ({name, mimeType:"application/json", buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([fixture("current.json", index), fixture("legacy.json", legacy)]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows").getByRole("button", {name:new RegExp("^" + hash)}).first().click();
    const panel = page.locator('section[aria-labelledby="related-record-heading"]');
    const observations = await panel.locator("dl").allTextContents();
    assert.equal(observations.length, 2);
    assert.ok(observations.some(text => text.includes('MemoText: "<a>\\u202e" (hex: 3c613ee280ae)') &&
      text.includes("PreconditionsTime bounds") && text.includes("Time bounds (Unix seconds)5 to unbounded (0)")));
    assert.ok(observations.some(text => text.includes("MemoUnavailable in this index") &&
      text.includes("PreconditionsUnavailable in this index")));
    const artifactLinks = panel.locator("dd a");
    assert.equal(await artifactLinks.count(), 2);
    for (const link of await artifactLinks.all()) {
      assert.equal(await link.textContent(), "View artifact by SHA-256");
      assert.equal(await link.getAttribute("href"), "artifact.html#reset=2025-06-18&sha256=" + "cd".repeat(32));
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("transaction explorer distinguishes fee bids, charged fees, and legacy omissions", async () => {
  const hash = "ab".repeat(32);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/fees",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_fees:[
      {fee_bid_stroops:"9223372036854775807", fee_charged_stroops:"9007199254740993"}
    ]}]};
  const legacy = {...index, source_uri:"s3://example/legacy",
    ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const fixture = (name, data) => ({name, mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([fixture("fees.json", index), fixture("legacy.json", legacy)]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:new RegExp(hash)}).click();
    const observations = await page.locator('section[aria-labelledby="related-record-heading"] dl').allTextContents();
    assert.equal(observations.length, 2);
    assert.ok(observations.some(text => text.includes("Fee bid (stroops)9223372036854775807") &&
      text.includes("Actual fee charged (stroops)9007199254740993")));
    assert.ok(observations.some(text => text.includes("Fee bid (stroops)Unavailable in this index") &&
      text.includes("Actual fee charged (stroops)Unavailable in this index")));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("ledger explorer displays recorded Soroban resource observations", async () => {
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"ab".repeat(32), source_uri:"s3://example/current",
    ledgers:[{sequence:2, transaction_hashes:[], soroban_resources:{
      state:"available", live_state_bytes:"18446744073709551615", evicted_key_count:0}}]};
  const fixture = (name, resources) => {
    const ledger = {sequence:2, transaction_hashes:[], ...resources};
    return {name:name + ".json", mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify({...index, source_uri:"s3://example/" + name,
        ledgers:[ledger]}))};
  };
  const files = [fixture("current", {soroban_resources:index.ledgers[0].soroban_resources}),
    fixture("classic", {soroban_resources:{state:"unsupported"}}), fixture("legacy", {})];
  await withPage(async page => {
    await open(page, "ledgers.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.getByRole("button", {name:"Browse historical ledgers"}).click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button").click();
    async function checkResources(details) {
      const values = await details.allTextContents();
      assert.equal(values.length, 3);
      assert.ok(values.some(text => text.includes("Live Soroban state (bytes)18446744073709551615") &&
        text.includes("Recorded Soroban eviction keys0")));
      assert.ok(values.some(text => text.includes("Not exposed by this metadata version")));
      assert.ok(values.some(text => text.includes("Live Soroban state (bytes)Unavailable in this index")));
    }
    await checkResources(page.locator('section[aria-labelledby="related-record-heading"] dl'));
    await page.getByRole("link", {name:"Open ledger detail page"}).click();
    await page.getByText("Select local search indexes to load this ledger.",{exact:true}).waitFor({state:"visible"});
    await page.locator("#ledger-indexes").setInputFiles(files);
    // The offline form renders in place; wait for the result instead of a navigation.
    await page.getByRole("button", {name:"Load ledger details"}).focus();
    await page.keyboard.press("Enter");
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    await checkResources(page.locator("#ledger-observations dl"));
  }, {width:375,height:800});
});

test("transaction explorer displays success, failure, fee-bump codes and legacy omissions", async () => {
  const hash = "ab".repeat(32);
  const index = (source, value) => ({schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/" + source,
    ledgers:[{sequence:2, transaction_hashes:[hash], ...(value ? {transaction_results:{[hash]:value}} : {})}]});
  const values = [{code:0,name:"txSUCCESS"},
    {code:-13,name:"txFEE_BUMP_INNER_FAILED",inner:{code:-1,name:"txFAILED"}}, null];
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles(values.map((value, i) => ({
      name:i + ".json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify(index(String(i), value)))
    })));
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows").getByRole("button", {name:new RegExp("^" + hash)}).first().click();
    const observations = await page.locator('section[aria-labelledby="related-record-heading"] dl').allTextContents();
    assert.equal(observations.length, 3);
    assert.ok(observations.some(text => text.includes("Transaction statusSuccess") &&
      text.includes("Transaction result codetxSUCCESS (0)")));
    assert.ok(observations.some(text => text.includes("Transaction statusFailure") &&
      text.includes("Transaction result codetxFEE_BUMP_INNER_FAILED (-13)") &&
      text.includes("Fee-bump inner result codetxFAILED (-1)")));
    assert.ok(observations.some(text => text.includes("Transaction statusUnavailable in this index") &&
      text.includes("Transaction result codeUnavailable in this index")));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("transaction explorer distinguishes fee bump and inner transaction details offline", async () => {
  const hash = "ab".repeat(32), inner = "12".repeat(32);
  const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/fee-bump",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_envelopes:{
      [hash]:{type:"fee-bump", fee_source:source, inner_hash:inner,
        inner_source:source, inner_sequence:"9007199254740993",
        inner_fee_bid_stroops:"4294967295", inner_operation_count:1}
    }}]};
  const legacy = {...index, source_uri:"s3://example/legacy",
    ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const ordinary = {...index, source_uri:"s3://example/ordinary",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_envelopes:{[hash]:{type:"v1"}}}]};
  const fixture = (name, data) => ({name, mimeType:"application/json", buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([
      fixture("bump.json", index), fixture("legacy.json", legacy), fixture("ordinary.json", ordinary)
    ]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:new RegExp(hash)}).click();
    const observations = await page.locator('section[aria-labelledby="related-record-heading"] dl').allTextContents();
    assert.equal(observations.length, 3);
    assert.ok(observations.some(text => text.includes("Envelope typeFee-bump") &&
      text.includes("Inner transaction hash" + inner) &&
      text.includes("Fee-bump fee source" + source) &&
      text.includes("Inner transaction sequence9007199254740993") &&
      text.includes("Inner fee bid (stroops)4294967295")));
    assert.ok(observations.some(text => text.includes("Envelope typeTransaction (v1)") &&
      !text.includes("Inner transaction hash")));
    assert.ok(observations.some(text => text.includes("Envelope typeUnavailable in this index")));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("transaction signatures display opaque hints and bytes without claiming signer identity", async () => {
  const hash = "ab".repeat(32), signature = "ff".repeat(64);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/signatures",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_signatures:{
      [hash]:{envelope:[{hint:"00112233", signature}], inner:[{hint:"00112233", signature:"ab"}]}
    }}]};
  const legacy = {...index, source_uri:"s3://example/legacy", ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const fixture = (name, data) => ({name, mimeType:"application/json", buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([fixture("signatures.json", index), fixture("legacy.json", legacy)]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:new RegExp(hash)}).click();
    const panel = page.locator('section[aria-labelledby="related-record-heading"]');
    const observations = await panel.locator("dl").allTextContents();
    assert.equal(observations.length, 2);
    assert.ok(observations.some(text => text.includes("Outer fee-bump envelope signature 1 hint (hex)00112233") &&
      text.includes("Outer fee-bump envelope signature 1 bytes (hex)" + signature) &&
      text.includes("Inner transaction envelope signature 1 bytes (hex)ab") &&
      text.includes("Signer identity, signature validity, and authorization are not established")));
    assert.ok(observations.some(text => text.includes("Envelope signaturesUnavailable in this index")));
    const artifactLinks = panel.locator("dd a");
    assert.equal(await artifactLinks.count(), 2);
    for (const link of await artifactLinks.all()) {
      assert.equal(await link.textContent(), "View artifact by SHA-256");
      assert.equal(await link.getAttribute("href"), "artifact.html#reset=2025-06-18&sha256=" + "cd".repeat(32));
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("transaction explorer displays scoped state mutations and distinguishes missing indexes", async () => {
  const hash = "ab".repeat(32), key = "00000009" + "12".repeat(32);
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/changes",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_state_changes:{
      [hash]:{count:1, rows:[{scope:"fee_processing", operation_index:null, stream_index:0,
        change_index:1, change_type:1, key_type:9, key_xdr:key}]}
    }}]};
  const legacy = {...index, source_uri:"s3://example/legacy",
    ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const empty = {...index, source_uri:"s3://example/empty",
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_state_changes:{[hash]:{count:0, rows:[]}}}]};
  const fixture = (name, data) => ({name, mimeType:"application/json", buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([
      fixture("changes.json", index), fixture("legacy.json", legacy), fixture("empty.json", empty)
    ]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:new RegExp(hash)}).click();
    const observations = await page.locator('section[aria-labelledby="related-record-heading"] dl').allTextContents();
    assert.equal(observations.length, 3);
    assert.ok(observations.some(text => text.includes("Recorded state mutations1") &&
      text.includes("Fee processing") && text.includes("Updated TTL") && text.includes(key)));
    assert.ok(observations.some(text => text.includes("Recorded state mutationsUnavailable in this index")));
    assert.ok(observations.some(text => text.includes("Recorded state mutations0")));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("transaction explorer shows submitted operations in original order", async () => {
  const hash = "ab".repeat(32);
  const index = (source, operations) => ({schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/" + source,
    ledgers:[{sequence:2, transaction_hashes:[hash],
      ...(operations === null ? {} : {transaction_operations:{[hash]:operations}})}]});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([["PAYMENT", "CREATE_ACCOUNT", "PAYMENT"], [], null].map((operations, i) => ({
      name:i + ".json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify(index(String(i), operations)))
    })));
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows").getByRole("button", {name:new RegExp("^" + hash)}).first().click();
    const panel = page.locator('section[aria-labelledby="related-record-heading"]');
    const observations = await panel.locator("dl").allTextContents();
    assert.equal(observations.length, 3);
    assert.ok(observations.some(text => text.includes("Operation 0 (zero-based)PAYMENTOperation 1 (zero-based)CREATE_ACCOUNTOperation 2 (zero-based)PAYMENT")));
    assert.ok(observations.some(text => text.includes("Submitted operations (original order)None")));
    assert.ok(observations.some(text => text.includes("Submitted operations (original order)Unavailable")));
    assert.match(await panel.textContent(), /not applied effects/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("operation filters combine with reset selection and clear pagination", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32);
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const index = (source, date, accounts) => ({schema:"stellar-testnet-search-v1",
    reset_date:date, artifact_sha256:hash, source_uri:source,
    ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["PAYMENT","CREATE_ACCOUNT","PAYMENT"]},
      ...(accounts ? {transaction_operation_accounts:{[hash]:[[account],[account],[]]}} : {})}]});
  const files = [index("current",reset,true),index("legacy",reset,false),
    index("other","2025-08-14",true)].map((data,i) =>
    ({name:i+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(data))}));
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#operation-reset").fill(reset);
    await page.locator("#operation-type").fill("payment");
    await page.locator("#operation-account").fill(account);
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),1);
    assert.deepEqual((await rows.first().locator("td").allTextContents()).slice(4,7),
      ["0","PAYMENT","current"]);
    await page.locator("#operation-account").fill("");
    assert.equal(await page.locator("#operation-output").isHidden(),true);
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    assert.equal(await rows.count(),4);
    await page.locator("#operation-account").fill("invalid");
    await page.getByRole("button",{name:"Browse operations"}).click();
    assert.match(await page.locator("#operation-status").textContent(),/valid Stellar G or M/);
    assert.equal(await page.locator("#operation-output").isHidden(),true);
  }, {width:375,height:800});
});

test("operation explorer displays submitted payment and path bounds", async () => {
  const hash = "ab".repeat(32), account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const native = {kind:"native"}, asset = {kind:"credit",code_hex:"55534400",issuer:account};
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["PAYMENT","PATH_PAYMENT_STRICT_RECEIVE","PAYMENT"]},
      transaction_operation_transfers:{[hash]:[
        {source:account,destination:account,asset,amount:"9223372036854775807"},
        {source:account,destination:account,send_asset:native,dest_asset:asset,
          send_amount:"20000000",dest_amount:"10000000",path:[]},null]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"transfers.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.match(await rows.nth(0).locator("td").nth(9).textContent(),/922337203685\.4775807 USD:/);
    assert.match(await rows.nth(1).locator("td").nth(9).textContent(),/Send maximum: 2\.0000000 XLM; Receive exact: 1\.0000000 USD:/);
    assert.match(await rows.nth(2).locator("td").nth(9).textContent(),/Unavailable/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});


test("operation explorer renders offer outcomes and recorded claims", async () => {
  const hash = "ab".repeat(32), seller = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const intent = {offer_id:"0",selling:"XLM",buying:"USD:" + seller,amount_units:"9007199254740993",price:[2,3]};
  const claim = {kind:1,seller,offer_id:"9007199254740993",sold:"XLM",sold_units:"7",
    bought:intent.buying,bought_units:"3"};
  const result = {code:"MANAGE_SELL_OFFER_SUCCESS",effect:2,remaining:null,claims:[claim],committed:true};
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["MANAGE_SELL_OFFER","PAYMENT","MANAGE_SELL_OFFER"]},
      transaction_operation_offers:{[hash]:[{...intent,result},null,{...intent,result:null}]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"offers.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    const cells = rows.nth(0).locator("td");
    assert.match(await cells.nth(11).textContent(),/Create request.*9007199254740993.*Deleted.*1 recorded claim.*Seller/);
    assert.equal(await rows.nth(1).locator("td").nth(11).textContent(),"Not applicable");
    assert.match(await rows.nth(2).locator("td").nth(11).textContent(),/Recorded result unavailable/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer shows account creation and submitted configuration", async () => {
  const hash = "ab".repeat(32), account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["CREATE_ACCOUNT","SET_OPTIONS","MANAGE_DATA","BUMP_SEQUENCE","SET_OPTIONS"]},
      transaction_operation_transfers:{[hash]:[
        {source:account,destination:account,asset:{kind:"native"},amount:"20000000"},null,null,null,null]},
      transaction_operation_configuration:{[hash]:[null,{source:account,master_weight:0,home_domain_hex:"6578616d706c652e6f7267"},
        {source:account,name_hex:"6b",value_hex:null},{source:account,bump_to:"9223372036854775807"},null]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"configuration.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.match(await rows.nth(0).locator("td").nth(9).textContent(),/Starting balance: 2\.0000000 XLM/);
    assert.match(await rows.nth(1).locator("td").nth(10).textContent(),/Master weight: 0; Home domain: "example\.org"/);
    assert.match(await rows.nth(2).locator("td").nth(10).textContent(),/Delete data entry/);
    assert.match(await rows.nth(3).locator("td").nth(10).textContent(),/9223372036854775807/);
    assert.match(await rows.nth(4).locator("td").nth(10).textContent(),/Unavailable/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer renders trustline limits and authorization changes", async () => {
  const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const asset = {kind:"credit",code_hex:"55534400",issuer:source};
  const details = [null,{source,asset,limit:"0",status:"unavailable",changes:null},
    {source,trustor:source,asset,set_flags:2,clear_flags:1,status:"success",changes:{count:1,rows:[
      {account:source,asset,change_index:1,change:1,before:{limit:"9007199254740993",flags:1},
        after:{limit:"9007199254740993",flags:2}}]}}];
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["PAYMENT","CHANGE_TRUST","SET_TRUST_LINE_FLAGS"]},
      transaction_operation_trustlines:{[hash]:details}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"trustlines.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    assert.equal(await rows.nth(0).locator("td").nth(12).textContent(),"Not applicable");
    assert.match(await rows.nth(1).locator("td").nth(12).textContent(),/Removal request.*Recorded result unavailable/);
    assert.match(await rows.nth(2).locator("td").nth(12).textContent(),/Set flags 0x2.*900719925\.4740993.*→.*maintain liabilities/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer shows submitted liquidity-pool deposits and withdrawals", async () => {
  const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const pool_id = "09".repeat(32);
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["LIQUIDITY_POOL_DEPOSIT","LIQUIDITY_POOL_WITHDRAW","LIQUIDITY_POOL_DEPOSIT"]},
      transaction_operation_transfers:{[hash]:[
        {source,pool_id,max_amount_a:"20000000",max_amount_b:"30000000",min_price:[1,3],max_price:[2,3]},
        {source,pool_id,shares:"10000000",min_amount_a:"5000000",min_amount_b:"9000000"},null]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"pools.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    assert.ok((await rows.nth(0).locator("td").nth(9).textContent()).includes(pool_id));
    assert.match(await rows.nth(0).locator("td").nth(9).textContent(),/Deposit maximum asset A: 2\.0000000.*Minimum price \(A\/B\): 1\/3/);
    assert.match(await rows.nth(1).locator("td").nth(9).textContent(),/Shares to redeem: 1\.0000000.*Withdraw minimum asset B: 0\.9000000/);
    assert.match(await rows.nth(2).locator("td").nth(9).textContent(),/Unavailable/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer displays submitted Soroban host functions", async () => {
  const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const target = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const type = "INVOKE_HOST_FUNCTION";
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:[type,type,type]},
      transaction_operation_host_functions:{[hash]:[
        {source,kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",target,target_type:"SC_ADDRESS_TYPE_CONTRACT",
          function_hex:"6d696e74",argument_count:1,authorization_count:2},
        {source,kind:"HOST_FUNCTION_TYPE_UPLOAD_CONTRACT_WASM",wasm_sha256:hash,wasm_bytes:123,authorization_count:0},
        null]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"host-functions.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    assert.match(await rows.nth(0).locator("td").nth(13).textContent(),/Function: mint; Arguments: 1; Authorization entries: 2/);
    assert.match(await rows.nth(1).locator("td").nth(13).textContent(),/Wasm bytes: 123/);
    assert.match(await rows.nth(2).locator("td").nth(13).textContent(),/Unavailable/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer renders claimable balance predicates and recorded outcomes", async () => {
  const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const balance_id = "00000000" + hash;
  const details = [{source,asset:{kind:"native"},amount:"7",claimants:[
    {destination:source,predicate:{kind:"relative",seconds:"9007199254740993"}}],
    result:{code:"CREATE_CLAIMABLE_BALANCE_SUCCESS",status:"rolled-back",balance_id}},
    {source,balance_id,result:{code:"CLAIM_CLAIMABLE_BALANCE_DOES_NOT_EXIST",status:"failed",balance_id:null}},
    {source,balance_id,result:{code:"CLAWBACK_CLAIMABLE_BALANCE_SUCCESS",status:"success",balance_id:null}}];
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["CREATE_CLAIMABLE_BALANCE","CLAIM_CLAIMABLE_BALANCE","CLAWBACK_CLAIMABLE_BALANCE"]},
      transaction_operation_claimable_balances:{[hash]:details}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"balances.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    assert.match(await rows.nth(0).locator("td").nth(14).textContent(),/9007199254740993 seconds.*Rolled back.*Uncommitted result balance ID/);
    assert.match(await rows.nth(1).locator("td").nth(14).textContent(),/Claim request.*Operation failed/);
    assert.match(await rows.nth(2).locator("td").nth(14).textContent(),/Clawback request.*Recorded operation success/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("operation explorer displays recorded result codes and committed mutation counts", async () => {
  const hash = "ab".repeat(32);
  const result = {outer:{name:"opINNER",code:0},inner:{name:"PAYMENT_SUCCESS",code:0},
    applied:true,effects:[[1,"ACCOUNT",2]]};
  const index = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
    artifact_sha256:hash,source_uri:"results",ledgers:[
      {sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:["PAYMENT"]}},
      {sequence:3,transaction_hashes:[hash],transaction_operations:{[hash]:["PAYMENT"]},
        transaction_operation_results:{[hash]:[result]}}
    ]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"results.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(index))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.match(await rows.nth(0).locator("td").last().textContent(),/PAYMENT_SUCCESS.*Updated ACCOUNT: 2/);
    assert.match(await rows.nth(1).locator("td").last().textContent(),/Unavailable/);
  }, {width:375,height:800});
});

test("operation explorer retains unknown operation XDR without decoding its arm", async () => {
  const hash = "ab".repeat(32), raw = Buffer.from("0000000000000063deadbeef","hex").toString("base64");
  const data = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:"source",
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:["FUTURE_OPERATION","FUTURE_OPERATION","PAYMENT"]},
      transaction_operation_raw:{[hash]:[{type_code:99,operation_xdr:raw},null,null]}}]};
  await withPage(async page => {
    await open(page,"operations.html");
    await page.locator("#indexes").setInputFiles({name:"future.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Browse operations"}).click();
    await page.locator("#operation-output").waitFor({state:"visible"});
    const rows = page.locator("#operation-rows tr");
    assert.equal(await rows.count(),3);
    const cell = rows.nth(0).locator("td").nth(8);
    assert.match(await cell.textContent(),/Unknown type.*type #99/);
    await cell.locator("summary").click();
    assert.equal(await cell.locator("code").textContent(),raw);
    assert.equal(await cell.locator("code").isVisible(),true);
    assert.match(await rows.nth(1).locator("td").nth(8).textContent(),/Raw operation XDR unavailable/);
    assert.equal(await rows.nth(2).locator("td").nth(8).locator("details").count(),0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("contract explorer searches reset-qualified ledger and transaction references offline", async () => {
  const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const hash = "ab".repeat(32), reset = "2025-06-18";
  const batch = (date, source, extra) => ({schema:"stellar-testnet-search-v1",reset_date:date,
    artifact_sha256:hash,source_uri:source,ledgers:[{sequence:2,transaction_hashes:[hash],
      contract_addresses:[address],...extra}]});
  const indexes = [batch(reset,"current",{transaction_contract_addresses:{[hash]:[address]},
    transaction_results:{[hash]:{code:-1,name:"txFAILED"}},
    transaction_operations:{[hash]:["INVOKE_HOST_FUNCTION"]},
    transaction_operation_host_functions:{[hash]:[{
      source:"GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF",
      kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",target:address,target_type:"SC_ADDRESS_TYPE_CONTRACT",
      function_hex:"6d696e74",argument_count:2,authorization_count:0,
      arguments:[{type:"SCV_U64",value:"18446744073709551615"},{type:"SCV_STRING",hex:"3c696d673ee280ae"}]
    }]}}),batch("2025-08-14","old-format",{})];
  await withPage(async page => {
    await open(page,"contracts.html");
    await page.locator("#contract-indexes").setInputFiles(indexes.map((index,i)=>({
      name:i+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(index))})));
    await page.locator("#contract-address").fill(address);
    await page.getByRole("button",{name:"Search contract activity"}).click();
    await page.locator("#contract-output").waitFor({state:"visible"});
    const rows = page.locator("#contract-rows tr");
    assert.equal(await rows.count(),3);
    assert.match(await rows.first().textContent(),/transaction metadata incomplete/);
    assert.match(await rows.last().textContent(),/Failed transaction/);
    assert.match(await rows.last().textContent(),/Operation 0: mint/);
    assert.match(await rows.last().textContent(),/Argument 0: SCV_U64 18446744073709551615/);
    assert.match(await rows.last().textContent(),/Argument 1: SCV_STRING "<img>\\u202e"/);
    assert.equal(await rows.last().locator("img").count(),0);
    assert.equal(await rows.last().getByRole("link",{name:"Contract details in reset "+reset}).getAttribute("href"),
      "contract.html#reset="+reset+"&contract="+address);
    await page.locator("#contract-reset").fill(reset);
    assert.equal(await page.locator("#contract-output").isHidden(),true);
    await page.getByRole("button",{name:"Search contract activity"}).click();
    await page.locator("#contract-output").waitFor({state:"visible"});
    assert.equal(await rows.count(),2);
    await rows.last().getByRole("button",{name:hash+" in reset "+reset+", ledger 2"}).click();
    assert.match(await page.locator("#related-record-heading").textContent(),/Transaction.*Reset/);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("contract detail references are reset-qualified, shareable, and offline", async () => {
  const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const reset = "2025-06-18", other = "2025-08-14", hash = "ab".repeat(32);
  const data = (date,source,ledgers) => ({schema:"stellar-testnet-search-v1",reset_date:date,
    source_uri:source,artifact_sha256:hash,ledgers});
  const ledger = (sequence,addresses) => ({sequence,transaction_hashes:[hash],
    ...(addresses === undefined ? {} : {contract_addresses:addresses})});
  const files = [data(reset,"first",Array.from({length:51},(_,i) => ledger(i+2,[contract]))),
    data(reset,"overlap",[ledger(2,[contract])]),data(reset,"legacy",[ledger(3)]),
    data(other,"other-reset",[ledger(2,[contract])])].map((index,i) =>
    ({name:i+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(index))}));
  await withPage(async page => {
    await open(page,"search.html#q="+contract);
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#search-reset").fill(reset);
    await page.locator("#search button[type=submit]").focus();
    await page.keyboard.press("Enter");
    await page.locator("#search-output").waitFor({state:"visible"});
    const link = page.locator("#search-rows").getByRole("link",{name:contract,exact:true}).first();
    const href = "contract.html#reset="+reset+"&contract="+contract;
    assert.equal(await link.getAttribute("href"),href);
    await link.focus();
    await Promise.all([page.waitForURL(new URL(href,base).href),page.keyboard.press("Enter")]);
    assert.equal(await page.locator("#contract-reset").inputValue(),reset);
    assert.equal(await page.locator("#contract-address").inputValue(),contract);
    await page.locator("#contract-indexes").setInputFiles(files);
    const submit = page.getByRole("button",{name:"Load contract details"});
    await submit.focus();
    await page.keyboard.press("Enter");
    await page.locator("#contract-detail").waitFor({state:"visible"});
    const rows = page.locator("#contract-rows tr");
    assert.equal(await rows.count(),50);
    assert.equal(await rows.first().getByRole("link").getAttribute("href"),"ledger.html#reset="+reset+"&ledger=2");
    assert.match(await page.locator("#contract-status").textContent(),/of 52.*lack contract address metadata/);
    await page.getByRole("button",{name:"Next page"}).click();
    assert.equal(await rows.count(),2);
    await page.locator("#contract-reset").fill(other);
    assert.equal(await page.locator("#contract-detail").isHidden(),true);
    await submit.focus();
    await page.keyboard.press("Enter");
    await page.locator("#contract-detail").waitFor({state:"visible"});
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().textContent(),/other-reset/);
    assert.equal(new URL(page.url()).hash,"#reset="+other+"&contract="+contract);
    await page.goBack();
    await page.waitForFunction(date => document.querySelector("#contract-reset").value === date,reset);
    assert.equal(await rows.count(),50);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("account detail references are reset-qualified, shareable, and offline", async () => {
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const reset = "2025-06-18", other = "2025-08-14", hash = "ab".repeat(32);
  const data = (date,source,ledgers) => ({schema:"stellar-testnet-search-v1",reset_date:date,
    source_uri:source,artifact_sha256:hash,ledgers});
  const ledger = (sequence,addresses) => ({sequence,transaction_hashes:[hash],
    ...(addresses === undefined ? {} : {account_addresses:addresses})});
  const files = [data(reset,"first",Array.from({length:51},(_,i) => ledger(i+2,[account]))),
    data(reset,"overlap",[ledger(2,[account])]),data(reset,"legacy",[ledger(3)]),
    data(other,"other-reset",[ledger(2,[account])])].map((index,i) =>
    ({name:i+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(index))}));
  await withPage(async page => {
    await open(page,"search.html#q="+account);
    await page.locator("#indexes").setInputFiles(files);
    await page.locator("#search-reset").fill(reset);
    await page.locator("#search button[type=submit]").focus();
    await page.keyboard.press("Enter");
    await page.locator("#search-output").waitFor({state:"visible"});
    const link = page.locator("#search-rows").getByRole("link",{name:account,exact:true}).first();
    const href = "account.html#reset="+reset+"&account="+account;
    assert.equal(await link.getAttribute("href"),href);
    await link.focus();
    await Promise.all([page.waitForURL(new URL(href,base).href),page.keyboard.press("Enter")]);
    assert.equal(await page.locator("#account-reset").inputValue(),reset);
    assert.equal(await page.locator("#account-address").inputValue(),account);
    await page.locator("#account-indexes").setInputFiles(files);
    const submit = page.getByRole("button",{name:"Load account details"});
    await submit.focus();
    await page.keyboard.press("Enter");
    await page.locator("#account-detail").waitFor({state:"visible"});
    const rows = page.locator("#account-rows tr");
    assert.equal(await rows.count(),50);
    assert.equal(await rows.first().getByRole("link").getAttribute("href"),"ledger.html#reset="+reset+"&ledger=2");
    assert.match(await page.locator("#account-status").textContent(),/of 52.*lack account address metadata/);
    assert.match(await page.locator("#account-coverage").textContent(),/^Partial history/);
    assert.match(await page.locator("#account-coverage").textContent(),/complete reset history are not established/);
    assert.match(await page.locator("main").textContent(),/Historical account state unavailable/);
    await page.getByRole("button",{name:"Next page"}).click();
    assert.equal(await rows.count(),2);
    await page.locator("#account-reset").fill(other);
    assert.equal(await page.locator("#account-detail").isHidden(),true);
    assert.match(await page.locator("#account-coverage").textContent(),/^History unavailable/);
    await submit.focus();
    await page.keyboard.press("Enter");
    await page.locator("#account-detail").waitFor({state:"visible"});
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().textContent(),/other-reset/);
    assert.equal(new URL(page.url()).hash,"#reset="+other+"&account="+account);
    await page.goBack();
    await page.waitForFunction(date => document.querySelector("#account-reset").value === date,reset);
    assert.equal(await rows.count(),50);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("account configuration history displays recorded evidence and paginates independently", async () => {
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const reset = "2025-06-18", hash = "ab".repeat(32);
  const before = {flags:0, master_weight:1, low_threshold:1, med_threshold:2, high_threshold:3,
    home_domain_hex:"", inflation_destination:null, signers:[]};
  const after = {...before, master_weight:0,
    signers:[{key_xdr:"00000000"+"11".repeat(32),weight:2}]};
  const index = {schema:"stellar-testnet-search-v1", reset_date:reset,
    source_uri:"configuration-source", artifact_sha256:hash, ledgers:[{
      sequence:2, transaction_hashes:[hash], account_addresses:[account],
      transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
      account_configuration_changes:Array.from({length:51},(_,change_index) => ({
        address:account, transaction_hash:hash, scope:"operation", stream_index:1,
        operation_index:0, change_index, before:change_index === 50 ? null : before, after
      }))
    }]};
  await withPage(async page => {
    await open(page,"account.html#reset="+reset+"&account="+account);
    await page.locator("#account-indexes").setInputFiles({
      name:"configuration.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(index))
    });
    await page.getByRole("button",{name:"Load account details"}).click();
    const section = page.locator("#account-configuration-history");
    await section.waitFor({state:"visible"});
    const rows = page.locator("#account-configuration-rows tr");
    assert.equal(await rows.count(),50);
    assert.match(await rows.first().textContent(),/Master weight: 1 → 0/);
    assert.match(await rows.first().textContent(),/weight 2/);
    assert.match(await rows.first().textContent(),/configuration-source/);
    await section.getByRole("button",{name:"Next configuration page"}).click();
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().textContent(),/prior unavailable/);
    await section.getByRole("button",{name:"Previous configuration page"}).click();
    assert.equal(await rows.count(),50);
    assert.equal(await page.locator("#account-rows tr").count(),1);
    await page.locator("#account-reset").fill("2025-08-14");
    assert.equal(await section.isHidden(),true);
    assert.equal(await rows.count(),0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("contract activity displays recorded event topics and data without live requests", async () => {
  const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  const hash = "ab".repeat(32);
  const index = {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
    source_uri:"archive",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      contract_addresses:[address],transaction_contract_events:{[hash]:[{
        address,event_index:0,type:1,source:"soroban",source_index:0,
        operation_index:null,stage:null,topics:[{xdr_hex:"0000000f000000046d696e74"},
          {xdr_hex:"0000000d00000200"+"ab".repeat(512)}],
        data:{xdr_hex:"0000000e000000073c656d3ee280ae00"}
      }]},transaction_contract_diagnostics:{[hash]:[]},
      transaction_diagnostic_availability:{[hash]:{state:"available",count:2}},
      transaction_results:{[hash]:{code:0,name:"txSUCCESS"}},
      contract_lifecycle:[{address,durability:1,key_xdr:"0000000600000001"+"00".repeat(32)+"000000030000006300000001",
         key_hash:"cd".repeat(32),kind:"ttl_updated",transaction_hash:hash,scope:"operation",
         stream_index:1,operation_index:0,change_index:1,before:100,after:200}],
       transaction_contract_storage:{[hash]:[{address,scope:"operation",operation_index:0,
        stream_index:1,change_index:0,change_type:1,durability:1,
        key_xdr:"0000000300000063",value_xdr:"0000000e000000073c656d3ee280ae00"}]}}]};
  await withPage(async page => {
    await open(page,"contracts.html");
    await page.locator("#contract-indexes").setInputFiles({
      name:"events.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(index))});
    await page.locator("#contract-address").fill(address);
    await page.getByRole("button",{name:"Search contract activity"}).click();
    await page.locator("#contract-output").waitFor({state:"visible"});
    const rows = page.locator("#contract-rows tr");
    assert.equal(await rows.count(),2);
    assert.equal(await rows.last().locator("td:visible").count(),6);
    assert.equal(await rows.last().locator("td").nth(11).isHidden(),true);
    const evidenceToggle = page.getByRole("button",{name:"Show technical evidence"});
    await evidenceToggle.click();
    assert.equal(await rows.last().locator("td:visible").count(),15);
    assert.equal(await evidenceToggle.count(),0);
    await page.getByRole("button",{name:"Hide technical evidence"}).click();
    assert.equal(await rows.last().locator("td:visible").count(),6);
    await page.getByRole("button",{name:"Show technical evidence"}).click();
    assert.equal(await rows.first().locator("td").nth(11).textContent(),"—");
    assert.match(await rows.last().locator("td").nth(11).textContent(),/Event 0 .*Topic 0: SCV_SYMBOL "mint"; Topic 1: Oversized XDR: 520 bytes; full original XDR retained in local index; Data: SCV_STRING "<em>\\u202e"/);
    assert.match(await rows.last().locator("td").nth(10).textContent(),/Updated persistent.*Key: SCV_U32 99.*Recorded value: SCV_STRING "<em>\\u202e"/);
    assert.equal(await rows.last().locator("em").count(),0);
    assert.match(await rows.first().locator("td").nth(13).textContent(),/No recorded matching lifecycle changes/);
    assert.match(await rows.last().locator("td").nth(13).textContent(),/TTL updated.*Prior live-until ledger: 100.*Recorded live-until ledger: 200/);
    assert.match(await rows.last().locator("td").nth(11).textContent(),/Source diagnostics recorded: yes \(2 transaction-wide\).*No recorded diagnostic observations from this contract/);
    assert.equal(await rows.first().getByRole("button",{name:/Download event and invocation record/}).count(),0);
    const eventLink = rows.last().getByRole("link", {name:/Original contract event 0/});
    assert.equal(await eventLink.getAttribute("href"), "contract-event.html#reset=2025-06-18&ledger=2&hash=" + hash + "&position=0&event=0");
    assert.equal(await rows.first().getByRole("link", {name:/Original contract event/}).count(), 0);
    const downloadButton = rows.last().getByRole("button",{name:/Download event and invocation record/});
    await downloadButton.focus();
    const [download] = await Promise.all([page.waitForEvent("download"),page.keyboard.press("Enter")]);
    assert.equal(download.suggestedFilename(),"contract-record-2025-06-18-2-0-"+address+"-"+hash+".json");
    const exported = JSON.parse(await readFile(await download.path(),"utf8"));
    assert.equal(exported.schema,"stellar-testnet-contract-record-v1");
    assert.equal(exported.contract_address,address);
    assert.equal(exported.verification,"not_checked");
    assert.equal(exported.source_uri,"archive");
    assert.deepEqual(exported.events,index.ledgers[0].transaction_contract_events[hash]);
    assert.deepEqual(exported.diagnostics,[]);
    assert.deepEqual(exported.diagnostic_availability,{state:"available",count:2});
    assert.deepEqual(exported.invocations,[]);
    assert.equal(exported.invocation_metadata_complete,false);
  });
});

test("ledger details display the protocol version of each reset-qualified index observation", async () => {
  const reset = "2025-06-18";
  const fixture = (date, source, version) => ({
    name:source + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({
      schema:"stellar-testnet-search-v1", reset_date:date,
      source_uri:"s3://example/" + source, artifact_sha256:"ab".repeat(32),
      ...(version === undefined ? {} : {manifest_sha256:version.toString(16).padStart(64, "0")}),
      ledgers:[{sequence:2, transaction_hashes:[],
        ...(version === undefined ? {} : {protocol_version:version})}]
    }))
  });
  await withPage(async page => {
    await open(page, "ledger.html#reset=" + reset + "&ledger=2");
    await page.locator("#ledger-indexes").setInputFiles([
      fixture(reset, "old-protocol", 0), fixture(reset, "new-protocol", 23),
      fixture(reset, "legacy"), fixture("2025-12-18", "different-reset", 29)
    ]);
    await page.getByRole("button", {name:"Load ledger details"}).click();
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    const versions = await page.locator("#ledger-observations dt").evaluateAll(
      nodes => nodes.filter(node => node.textContent === "Protocol version")
        .map(node => node.nextElementSibling.textContent));
    assert.deepEqual(versions, ["0", "23", "Unavailable — regenerate this index"]);
    const digests = label => page.locator("#ledger-observations dt").evaluateAll(
      (nodes, label) => nodes.filter(node => node.textContent === label)
        .map(node => node.nextElementSibling.textContent), label);
    assert.deepEqual(await digests("Recorded artifact SHA-256"), Array(3).fill("ab".repeat(32)));
    assert.deepEqual(await digests("Recorded manifest SHA-256"),
      ["0".repeat(64), "17".padStart(64, "0"), "Unavailable — regenerate this index"]);
  });
});

test("ledger explorer combines local filters and distinguishes missing historical metadata", async () => {
  const stamp = "2025-06-18T12:00:00";
  const seconds = String(Date.parse(stamp + "Z") / 1000);
  const fixture = reset => ({name:reset + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({
      schema:"stellar-testnet-search-v1", reset_date:reset,
      artifact_sha256:"ab".repeat(32), source_uri:"s3://example/" + reset,
      ledgers:[{sequence:2, close_time:seconds, protocol_version:22, transaction_hashes:[]},
        {sequence:3, transaction_hashes:[]}]
    }))});
  await withPage(async page => {
    await open(page, "ledgers.html");
    await page.locator("#indexes").setInputFiles([fixture("2025-06-18"), fixture("2025-08-14")]);
    await page.locator("#search-reset").fill("2025-06-18");
    await page.locator("#ledger-from").fill(stamp.slice(0, 16));
    await page.locator("#ledger-to").fill(stamp.slice(0, 16));
    await page.locator("#ledger-protocol").fill("22");
    const submit = page.locator("#search button[type=submit]");
    await submit.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    const rows = page.locator("#search-rows tr");
    assert.equal(await rows.count(), 1);
    assert.match(await rows.first().textContent(), /2025-06-18T12:00:00\.000Z/);
    assert.match(await page.locator("#search-status").textContent(), /1 potentially matching observation/);
    await page.locator("#query").fill("3");
    assert.equal(await page.locator("#search-output").isVisible(), false);
    await page.locator("#ledger-from").fill("");
    await page.locator("#ledger-to").fill("");
    await page.locator("#ledger-protocol").fill("");
    await submit.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 1);
    assert.match(await rows.first().textContent(), /Unknown/);
    assert.match(await rows.first().textContent(), /2025-06-18/);
  }, {width:375,height:800});
});

test("transaction explorer displays source account and exact sequence without guessing legacy metadata", async () => {
  const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"cd".repeat(32), source_uri:"s3://example/current",
    ledgers:[{sequence:2, transaction_hashes:[hash],
      transaction_sources:{[hash]:{source_account:source, sequence_number:"9223372036854775807"}}}]};
  const legacy = {...index, source_uri:"s3://example/legacy", ledgers:[{sequence:2, transaction_hashes:[hash]}]};
  const fixture = (name, data) => ({name, mimeType:"application/json", buffer:Buffer.from(JSON.stringify(data))});
  await withPage(async page => {
    await open(page, "transactions.html");
    await page.locator("#indexes").setInputFiles([fixture("current.json", index), fixture("legacy.json", legacy)]);
    await page.locator("#query").fill(hash);
    await page.locator("#search button[type=submit]").click();
    await page.locator("#search-output").waitFor({state:"visible"});
    await page.locator("#search-rows tr").first().getByRole("button", {name:hash + " in reset 2025-06-18, ledger 2"}).click();
    const details = page.locator('section[aria-labelledby="related-record-heading"] dl');
    assert.equal(await details.count(), 2);
    assert.match(await details.first().textContent(), new RegExp("Source account" + source));
    assert.match(await details.first().textContent(), /Sequence number9223372036854775807/);
    assert.match(await details.last().textContent(), /Source accountUnavailable in this index/);
    assert.match(await details.last().textContent(), /Sequence numberUnavailable in this index/);
  }, {width:375,height:800});
});

test("ledger details display both recorded header hashes and distinguish legacy indexes", async () => {
  const ledgerHash = "12".repeat(32), previousHash = "34".repeat(32);
  const fixture = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"56".repeat(32), source_uri:"s3://example/batch",
    record_verification:{xdr:"canonical-round-trip", sequence:"exact-inclusive-range", first:2, last:3},
    ledgers:[{sequence:2, transaction_hashes:[], ledger_hash:ledgerHash,
      previous_ledger_hash:previousHash}, {sequence:3, transaction_hashes:[]}]};
  await withPage(async page => {
    await open(page, "ledgers.html");
    await page.locator("#indexes").setInputFiles({name:"hashes.json", mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(fixture))});
    await page.getByRole("button", {name:"Browse historical ledgers"}).click();
    const rows = page.locator("#search-rows tr");
    await rows.last().getByRole("button").click();
    const details = page.locator("section[aria-labelledby=related-record-heading]");
    assert.equal(await details.locator("dt").filter({hasText:/^Ledger hash$/}).locator("xpath=following-sibling::dd[1]").textContent(), ledgerHash);
    assert.equal(await details.locator("dt").filter({hasText:/^Previous ledger hash$/}).locator("xpath=following-sibling::dd[1]").textContent(), previousHash);
    await details.getByRole("button", {name:"Next ledger 3"}).click();
    for (const label of ["Ledger hash", "Previous ledger hash"]) {
      assert.equal(await details.locator("dt").filter({hasText:new RegExp("^" + label + "$")}).locator("xpath=following-sibling::dd[1]").textContent(), "Unavailable — regenerate this index");
    }
    await details.getByRole("button", {name:"Previous ledger 2"}).click();
    await Promise.all([
      page.waitForURL("**/ledger.html#reset=2025-06-18&ledger=2"),
      details.getByRole("link", {name:"Open ledger detail page"}).click()
    ]);
    await page.getByText("Select local search indexes to load this ledger.", {exact:true}).waitFor({state:"visible"});
    await page.locator("#ledger-indexes").setInputFiles({name:"hashes.json", mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(fixture))});
    await page.getByRole("button", {name:"Load ledger details"}).focus();
    await page.keyboard.press("Enter");
    const dedicated = page.locator("#ledger-observations");
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    assert.equal(await dedicated.locator("dt").filter({hasText:/^Ledger hash$/}).locator("xpath=following-sibling::dd[1]").textContent(), ledgerHash);
    assert.equal(await dedicated.locator("dt").filter({hasText:/^Previous ledger hash$/}).locator("xpath=following-sibling::dd[1]").textContent(), previousHash);
    assert.equal(await dedicated.locator("dt").filter({hasText:/^XDR decoding$/}).locator("xpath=following-sibling::dd[1]").textContent(),
      "Passed at index export (recorded only; canonical round-trip)");
    assert.equal(await dedicated.locator("dt").filter({hasText:/^Ledger sequence verification$/}).locator("xpath=following-sibling::dd[1]").textContent(),
      "Passed at index export (recorded only; exact range 2–3)");
    await page.getByRole("link", {name:"Next ledger 3"}).click();
    await page.waitForFunction(() => document.querySelector("#ledger-title").textContent.startsWith("Ledger 3"));
    for (const label of ["Ledger hash", "Previous ledger hash"]) {
      assert.equal(await dedicated.locator("dt").filter({hasText:new RegExp("^" + label + "$")}).locator("xpath=following-sibling::dd[1]").textContent(), "Unavailable — regenerate this index");
    }
  }, {width:375,height:800});
});

test("ledger detail displays recorded bucket-list and additional header fields", async () => {
  const bucket = "ab".repeat(32);
  const fixture = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"ef".repeat(32), source_uri:"local", ledgers:[
      {sequence:2, transaction_hashes:[], header_fields:{
        bucket_list_hash:bucket, skip_list:Array(4).fill("cd".repeat(32)),
        total_coins:"9223372036854775807", fee_pool:"0", inflation_seq:0,
        id_pool:"18446744073709551615", base_fee:100, base_reserve:5000000, max_tx_set_size:1000
      }}, {sequence:3, transaction_hashes:[]}
    ]};
  await withPage(async page => {
    await open(page, "ledger.html#reset=2025-06-18&ledger=2");
    await page.locator("#ledger-indexes").setInputFiles({name:"headers.json", mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(fixture))});
    await page.getByRole("button", {name:"Load ledger details"}).focus();
    await page.keyboard.press("Enter");
    const observations = page.locator("#ledger-observations");
    await observations.getByText(bucket, {exact:true}).waitFor();
    assert.equal(await observations.getByText("18446744073709551615", {exact:true}).count(), 1);
    assert.equal(await observations.getByText("cd".repeat(32), {exact:true}).count(), 4);
    await page.getByRole("link", {name:"Next ledger 3"}).click();
    await observations.getByText("Not recorded in this index — regenerate the index", {exact:true}).waitFor();
  }, {width:375,height:800});
});

test("ledger header XDR and decoded JSON are visible, wrapped, and source-specific", async () => {
  const decoded = JSON.stringify({ledger_seq:{uint32:"3"}, hash:"a".repeat(64), text:"<img src=x>"}, null, 2);
  const xdr = Buffer.alloc(320).toString("base64");
  const index = {schema:"stellar-testnet-search-v1", reset_date:"2025-06-18",
    artifact_sha256:"ab".repeat(32), source_uri:"s3://example/header",
    ledgers:[{sequence:3, transaction_hashes:[], ledger_header:{decoded, xdr},
      ledger_hash:createHash("sha256").update(Buffer.from(xdr, "base64")).digest("hex")}]};
  const legacy = {...index, source_uri:"s3://example/legacy", ledgers:[{sequence:3, transaction_hashes:[]}]};
  const mismatch = {...index, source_uri:"s3://example/mismatch",
    ledgers:[{...index.ledgers[0], ledger_hash:"ff".repeat(32)}]};
  const files = [index, legacy, mismatch].map((data, i) => ({name:i + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify(data))}));
  await withPage(async page => {
    await open(page, "ledger.html#reset=2025-06-18&ledger=3");
    await page.locator("#ledger-indexes").setInputFiles(files);
    await page.getByRole("button", {name:"Load ledger details"}).click();
    await page.locator("#ledger-detail").waitFor({state:"visible"});
    assert.deepEqual(await page.locator("#ledger-observations pre").allTextContents(), [decoded, xdr, decoded, xdr]);
    const observations = page.locator("#ledger-observations section");
    await observations.nth(0).getByText("Match — SHA-256 of indexed header bytes equals the recorded ledger hash", {exact:true}).waitFor();
    await observations.nth(1).getByText("Unavailable — header XDR or recorded ledger hash missing", {exact:true}).waitFor();
    await observations.nth(2).getByText("Mismatch — SHA-256 of indexed header bytes differs from the recorded ledger hash", {exact:true}).waitFor();
    assert.equal(await page.locator("#ledger-observations img").count(), 0);
    assert.match(await page.locator("#ledger-observations section").nth(1).textContent(), /Unavailable in this index/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  }, {width:375,height:800});
});

test("account detail displays recorded balance changes and reset isolation", async () => {
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const hash = "ab".repeat(32), reset = "2025-06-18";
  const row = {asset:{kind:"native"},entry_type:0,change:1,before:{balance:"9007199254740993"},
    after:{balance:"9007199254740893"},scope:"fee_processing",transaction_index:0,
    operation_index:null,upgrade_index:null,stream_index:0,change_index:1};
  const file = (date,source,changes) => ({
    name:source+".json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify({
      schema:"stellar-testnet-search-v1",reset_date:date,source_uri:source,artifact_sha256:hash,
      ledgers:[{sequence:2,transaction_hashes:[hash],account_addresses:[account],
        ...(changes ? {account_balance_changes:changes} : {})}]}))});
  const detail = {[account]:{count:1,rows:[row]}};
  await withPage(async page => {
    await open(page,"account.html#reset="+reset+"&account="+account);
    await page.locator("#account-indexes").setInputFiles([
      file(reset,"recorded",detail),file(reset,"legacy"),file("2025-08-14","other",detail)]);
    await page.getByRole("button",{name:"Load account details"}).click();
    await page.locator("#account-balance-detail").waitFor({state:"visible"});
    const rows = page.locator("#account-balance-rows tr");
    assert.equal(await rows.count(),1);
    assert.match(await rows.first().textContent(),/Fee processing.*XLM.*900719925\.4740993.*900719925\.4740893.*recorded/);
    assert.match(await page.locator("#account-balance-status").textContent(),/1 ledger observation.*lack balance-change metadata/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
  }, {width:375,height:800});
});

test("transactions browse and filter paginated local observations by hash and reset", async () => {
  const hash = "ab".repeat(32), other = "cd".repeat(32);
  const fixture = (reset, hashes) => ({name:reset + ".json", mimeType:"application/json",
    buffer:Buffer.from(JSON.stringify({schema:"stellar-testnet-search-v1", reset_date:reset,
      artifact_sha256:"ef".repeat(32), source_uri:"s3://example/" + reset,
      ledgers:[{sequence:2, transaction_hashes:hashes}]}))});
  await withPage(async page => {
    await open(page, "transactions.html");
    const input = page.locator("#indexes");
    const submit = page.locator("#search button[type=submit]");
    const rows = page.locator("#search-rows tr");
    const next = page.getByRole("button", {name:"Next page"});
    const previous = page.getByRole("button", {name:"Previous page"});
    await input.setInputFiles([fixture("2025-06-18", [hash]),
      fixture("2025-12-18", [...Array(50).fill(other), hash])]);
    await submit.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 50);
    assert.match(await rows.first().textContent(), /2025-12-18/);
    await next.click();
    assert.equal(await rows.count(), 2);
    assert.equal(await next.isDisabled(), true);
    await previous.click();
    assert.equal(await rows.count(), 50);
    await page.locator("#query").fill(hash.toUpperCase());
    await submit.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 2);
    await page.locator("#search-reset").fill("2025-06-18");
    await submit.click();
    await page.locator("#search-output").waitFor({state:"visible"});
    assert.equal(await rows.count(), 1);
    await rows.first().getByRole("button", {name:hash + " in reset 2025-06-18, ledger 2"}).click();
    assert.match(await page.locator("#related-record-heading").textContent(), /2025-06-18/);
    await page.locator("#query").fill(other);
    await submit.click();
    await page.waitForFunction(() => document.querySelector("#search-status").textContent.includes("No transaction observations"));
    assert.equal(await page.locator("#search-output").isVisible(), false);
  }, {width:375,height:800});
});

test("asset detail pages distinguish native and issued XLM, resets, and related identities offline", async () => {
  const reset = "2025-06-18", issuer = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  await withPage(async page => {
    await open(page,"assets.html");
    await page.getByRole("link",{name:"Open reset-qualified asset details"}).click();
    await page.waitForFunction(() => document.querySelector("#asset-status").textContent.includes("Select an asset type"));
    await page.locator("#asset-reset").fill(reset);
    const submit = page.getByRole("button",{name:"Open asset details"});
    await submit.click({noWaitAfter:true});
    await page.locator("#asset-detail").waitFor({state:"visible"});
    assert.equal(new URL(page.url()).hash,"#reset="+reset+"&type=native");
    assert.match(await page.locator("#asset-title").textContent(),/Native XLM/);
    await page.locator("#asset-type").selectOption("credit");
    await page.locator("#asset-code").fill("XLM");
    await page.locator("#asset-issuer").fill(issuer);
    await submit.click({noWaitAfter:true});
    await page.locator("#asset-detail").waitFor({state:"visible"});
    const issued = "#reset="+reset+"&type=credit&code=XLM&issuer="+issuer;
    assert.equal(new URL(page.url()).hash,issued);
    assert.equal(await page.locator("#asset-fields").getByRole("link",{name:issuer}).getAttribute("href"),
      "account.html#reset="+reset+"&account="+issuer);
    await page.reload();
    await page.locator("#asset-detail").waitFor({state:"visible"});
    assert.equal(await page.locator("#asset-code").inputValue(),"XLM");
    assert.match(await page.locator("#asset-status").textContent(),/not proof of existence/);
    await page.locator("#asset-reset").fill("2025-08-14");
    await submit.click({noWaitAfter:true});
    await page.locator("#asset-detail").waitFor({state:"visible"});
    assert.equal(new URL(page.url()).hash,issued.replace(reset,"2025-08-14"));
    await page.goBack();
    await page.waitForFunction(date => document.querySelector("#asset-reset").value === date,reset);
    await page.locator("#asset-type").selectOption("contract");
    await page.locator("#asset-id").fill(contract);
    await submit.click({noWaitAfter:true});
    await page.locator("#asset-detail").waitFor({state:"visible"});
    assert.equal(await page.locator("#asset-fields").getByRole("link",{name:contract}).getAttribute("href"),
      "contract.html#reset="+reset+"&contract="+contract);
    // Fragment-only navigation has no HTTP response.
    const malformed = issued+"&code=XLM";
    await page.goto(new URL("asset.html"+malformed,base).href);
    assert.equal(new URL(page.url()).hash,malformed);
    await page.waitForFunction(() => document.querySelector("#asset-status").textContent.includes("Invalid asset detail reference"));
    assert.equal(await page.locator("#asset-detail").isHidden(),true);
    assert.match(await page.locator("#asset-status").textContent(),/Invalid asset detail reference/);
  });
});

test("account market view displays contextual claims, exact sellers, and pool bounds locally", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32), pool_id = "09".repeat(32);
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const claim = {kind:1,seller:account,offer_id:"1",sold:"XLM",sold_units:"9007199254740993",
    bought:"USD:"+account,bought_units:"7"};
  const types = ["MANAGE_SELL_OFFER","LIQUIDITY_POOL_WITHDRAW"];
  const offer = {offer_id:"0",selling:"XLM",buying:claim.bought,amount_units:"1",price:[1,1],
    result:{code:"MANAGE_SELL_OFFER_SUCCESS",effect:2,remaining:null,claims:[claim],committed:false}};
  const transfer = {source:account,pool_id,shares:"7",min_amount_a:"0",min_amount_b:"0"};
  const data = {schema:"stellar-testnet-search-v1",reset_date:reset,artifact_sha256:hash,
    source_uri:"market-source",ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:types},transaction_operation_accounts:{[hash]:[[],[account]]},
      transaction_operation_offers:{[hash]:[offer,null]},transaction_operation_transfers:{[hash]:[null,transfer]}}]};
  await withPage(async page => {
    await open(page,"account.html#reset="+reset+"&account="+account);
    await page.locator("#account-indexes").setInputFiles({name:"market.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(data))});
    await page.getByRole("button",{name:"Load account details"}).click();
    await page.locator("#account-market").waitFor({state:"visible"});
    const rows = page.locator("#account-market-rows tr");
    assert.equal(await rows.count(),2);
    assert.match(await rows.first().textContent(),/Exact seller.*Rolled-back claim.*9007199254740993/);
    assert.match(await rows.last().textContent(),/Pool operation reference.*Shares to redeem.*Unavailable/);
    assert.ok((await rows.last().textContent()).includes(pool_id));
    assert.equal(await rows.first().getByRole("link").getAttribute("href"),"ledger.html#reset="+reset+"&ledger=2");
    assert.match(await page.locator("#account-market-status").textContent(),/incomplete market metadata/);
    await page.locator("#account-reset").fill("2025-08-14");
    assert.equal(await page.locator("#account-market").isHidden(),true);
    await page.getByRole("button",{name:"Load account details"}).click();
    await page.locator("#account-market").waitFor({state:"visible"});
    assert.equal(await rows.count(),0);
    assert.match(await page.locator("#account-market-status").textContent(),/No selected indexes/);
  },{width:375,height:800});
});

test("independent artifact checks remain per observation and use actual local bytes", async () => {
  const reset = "2025-06-18", hash = "ab".repeat(32);
  const bytes = Buffer.from("compressed fixture bytes");
  const digest = createHash("sha256").update(bytes).digest("hex");
  const indexes = [digest, "cd".repeat(32)].map((artifact_sha256, i) => ({
    name:i+".json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify({
      schema:"stellar-testnet-search-v1", reset_date:reset, artifact_sha256,
      source_uri:"source-"+i, ledgers:[{sequence:2,transaction_hashes:[hash]}]
    }))
  }));
  await withPage(async page => {
    for (const [kind, suffix] of [["ledger", ""], ["transaction", "&hash="+hash]]) {
      await open(page, kind+".html#reset="+reset+"&ledger=2"+suffix);
      await page.locator("#"+kind+"-indexes").setInputFiles(indexes);
      await page.getByRole("button", {name:"Load "+kind+" details"}).click();
      const forms = page.locator("#"+kind+"-observations form");
      await forms.first().waitFor({state:"visible"});
      assert.equal(await forms.count(), 2);
      const first = forms.nth(0), second = forms.nth(1);
      const status = form => form.locator("..").getByRole("status");
      assert.match(await status(first).textContent(), /^Not checked/);
      for (const form of [first, second]) {
        await form.getByLabel("Original compressed artifact").setInputFiles({
          name:"batch.xdr.zst",mimeType:"application/octet-stream",buffer:bytes
        });
        await form.getByLabel("Independent artifact SHA-256").fill(digest);
        await form.getByRole("button", {name:"Check independent artifact digest"}).click();
        await status(form).filter({hasText:/Computed SHA-256/}).waitFor();
      }
      assert.match(await status(first).textContent(), /^Matched/);
      assert.match(await status(second).textContent(), /^Mismatch.*recorded index digest differs/);
      await first.getByLabel("Independent artifact SHA-256").fill("ef".repeat(32));
      assert.match(await status(first).textContent(), /^Not checked/);
      await first.getByRole("button", {name:"Check independent artifact digest"}).click();
      await status(first).filter({hasText:/Mismatch.*supplied pin differs/}).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),true);
    }
  }, {width:375,height:800});
});

test("search metadata describes public landing pages without indexing unresolved record shells", async () => {
  const site = "https://testnet-archive-web.vercel.app/";
  const indexable = new Set(["index", "resets", "coverage", "downloads", "accounts",
    "assets", "contracts", "ledgers", "operations", "transactions"]);
  const unindexable = new Set(["account", "artifact", "asset", "contract", "contract-event",
    "ledger", "operation", "transaction", "provenance", "verification", "local", "search", "status"]);
  const pages = (await readdir(new URL("../../web/", import.meta.url)))
    .filter(name => name.endsWith(".html")).map(name => name.slice(0, -5));
  assert.deepEqual(pages.sort(), [...indexable, ...unindexable].sort());
  const descriptions = new Set();
  for (const name of pages) {
    const html = await readFile(new URL("../../web/" + name + ".html", import.meta.url), "utf8");
    const head = html.match(/<head>([\s\S]*?)<\/head>/)?.[1];
    assert.ok(head, name);
    const desc = [...head.matchAll(/<meta name="description" content="([^"]+)">/g)];
    assert.equal(desc.length, 1, name);
    assert.ok(desc[0][1].length >= 50 && desc[0][1].length <= 160, name);
    assert.ok(!descriptions.has(desc[0][1]), name);
    descriptions.add(desc[0][1]);
    const canonical = [...head.matchAll(/<link rel="canonical" href="([^"]+)">/g)];
    const robots = [...head.matchAll(/<meta name="robots" content="([^"]+)">/g)];
    if (indexable.has(name)) {
      assert.deepEqual(canonical.map(match => match[1]), [site + (name === "index" ? "" : name + ".html")], name);
      assert.equal(robots.length, 0, name);
    } else {
      assert.equal(canonical.length, 0, name);
      assert.deepEqual(robots.map(match => match[1]), ["noindex, follow"], name);
    }
  }
});

test("service status shows dated observations and fails closed when stale or unavailable", async () => {
  await withPage(async page => {
    const snapshot = {schema:"stellar-testnet-service-status-v1",
      observed_at_utc:new Date().toISOString(),
      services:{explorer:"operational",catalog_api:"degraded",retained_downloads:"unknown"}};
    await page.route("**/service-status.json", route => route.fulfill({json:snapshot}));
    await open(page, "status.html");
    await page.locator('[data-service="explorer"]').getByText("Operational", {exact:true}).waitFor();
    assert.equal(await page.locator('[data-service="catalog_api"]').textContent(), "Degraded");
    assert.equal(await page.locator('[data-service="retained_downloads"]').textContent(), "Unknown");
    assert.match(await page.locator("#service-observation").textContent(), /Observed at/);
    await page.unroute("**/service-status.json");
    await page.route("**/service-status.json", route => route.fulfill({json:{
      ...snapshot,observed_at_utc:"2025-01-01T00:00:00Z"}}));
    await page.reload();
    await page.getByText(/Stale observation from/).waitFor();
    assert.deepEqual(await page.locator("[data-service]").allTextContents(), ["Unknown","Unknown","Unknown"]);
    await page.unroute("**/service-status.json");
    await page.route("**/service-status.json", route => route.fulfill({status:404}));
    await page.reload();
    await page.getByText("No current service observation is available.", {exact:true}).waitFor();
    assert.deepEqual(await page.locator("[data-service]").allTextContents(), ["Unknown","Unknown","Unknown"]);
    await page.getByRole("link", {name:"historical ledger coverage",exact:true}).click();
    await page.getByRole("heading", {name:"Historical ledger coverage",exact:true}).waitFor();
  });
});
