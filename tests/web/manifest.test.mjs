import "./record-navigation.test.mjs";
import test from "node:test";
import assert from "node:assert/strict";
import {File} from "node:buffer";
import {webcrypto} from "node:crypto";
if (!globalThis.crypto) Object.defineProperty(globalThis, "crypto", {value:webcrypto});
import {capture, verify, inspect, strictManifest, validDate, validateBounds, MAX_ARTIFACT, sha256} from "../../web/manifest.mjs";
const artifact = new File(["abc"], "batch.xdr.zst");
const make = () => capture(artifact, "2026-08-14", "s3://example/batch", 2, 63);
const asFile = text => new File([text], "manifest.json");

test("known SHA-256 vector and capture/verify round trip", async () => {
  const record = await make();
  assert.equal(record.manifest.artifact_sha256, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  const result = await verify(artifact, asFile(record.json), record.manifest.artifact_sha256, record.manifestHash);
  assert.equal(result.metadataPinned, true);
  assert.equal(result.artifactPinned, true);
  assert.deepEqual(result.manifest, record.manifest);
});

test("same-size mutation and wrong pins fail", async () => {
  const record = await make();
  await assert.rejects(verify(new File(["abd"], "batch"), asFile(record.json)), /digest differs/);
  await assert.rejects(verify(artifact, asFile(record.json), "0".repeat(64)), /artifact hash does not match/);
  await assert.rejects(verify(artifact, asFile(record.json), "", "0".repeat(64)), /manifest hash does not match/);
});

test("metadata edits cannot pass an independent manifest pin", async () => {
  const record = await make();
  const changed = JSON.stringify({...record.manifest, reset_date:"2026-08-15"});
  const result = await verify(artifact, asFile(changed), record.manifest.artifact_sha256);
  assert.equal(result.metadataPinned, false);
  await assert.rejects(verify(artifact, asFile(changed), "", record.manifestHash), /manifest hash does not match/);
});

test("duplicate keys, escaped aliases, and numeric types are rejected", () => {
  assert.throws(() => strictManifest('{"a":1,"\\u0061":2}'), /Duplicate/);
  assert.throws(() => strictManifest('{"a":{"x":1,"x":2}}'), /Duplicate/);
  assert.throws(() => strictManifest('{"size":1.0}'), /integers/);
  assert.deepEqual(strictManifest('{"a":[{"x":1},{"x":2}]}'), {a:[{x:1},{x:2}]});
});

test("date and ledger bounds", () => {
  assert.equal(validDate("2026-02-30"), false);
  assert.equal(validDate("2024-02-29"), true);
  assert.equal(validDate("0000-01-01"), false);
  assert.throws(() => validateBounds(2, 2**32));
  assert.throws(() => validateBounds(true, 3));
});

test("invalid metadata and browser size limit fail", async () => {
  const record = await make();
  const invalid = JSON.stringify({...record.manifest, verification_scope:"consensus verified"});
  await assert.rejects(verify(artifact, asFile(invalid)), /verification scope/);
  await assert.rejects(capture({size:MAX_ARTIFACT + 1}, "2026-08-14", "source", 2, 63), /browser limit/);
});

test("Python-generated v1 manifest is accepted", async () => {
  const record = await make();
  const pythonStyle = {...record.manifest, captured_at_utc:"2026-08-14T10:00:00.123456+00:00"};
  const raw = JSON.stringify(pythonStyle, null, 2) + "\n";
  const pin = await sha256(new TextEncoder().encode(raw));
  assert.equal((await verify(artifact, asFile(raw), "", pin)).metadataPinned, true);
});

test("inspect validates metadata without artifact bytes", async () => {
  const record = await make();
  const result = await inspect(asFile(record.json), record.manifestHash);
  assert.equal(result.metadataPinned, true);
  assert.equal(result.manifest.artifact_name, artifact.name);
  assert.equal(Object.hasOwn(result, "artifactPinned"), false);
  await assert.rejects(inspect(asFile(record.json), "0".repeat(64)), /manifest hash does not match/);
});

import {resetCoverage, formatRanges} from "../../web/coverage/coverage.mjs";

test("reset coverage merges claims without double counting or crossing resets", async () => {
  const row = async (reset, first, last) => {
    const record = await capture(artifact, reset, "s3://example/batch", first, last);
    return inspect(asFile(record.json));
  };
  const rows = await Promise.all([
    row("2026-08-14", 15, 20), row("2026-08-14", 5, 9),
    row("2026-08-14", 8, 12), row("2026-08-14", 13, 14),
    row("2026-08-14", 5, 9), row("2026-05-01", 2, 3),
    row("2026-08-14", 23, 23)
  ]);
  rows.push({status:"Invalid", error:"bad manifest"});
  assert.deepEqual(resetCoverage(rows), [
    {reset_date:"2026-05-01", manifest_count:1, covered_ranges:[{first:2,last:3}],
      covered_ledger_count:2, missing_ranges:[], assessed_through:3, tail_unknown:true},
    {reset_date:"2026-08-14", manifest_count:6, covered_ranges:[{first:5,last:20},{first:23,last:23}],
      covered_ledger_count:17, missing_ranges:[{first:2,last:4},{first:21,last:22}],
      assessed_through:23, tail_unknown:true}
  ]);
  assert.equal(formatRanges(resetCoverage(rows)[1].covered_ranges), "5 – 20, 23");
  assert.equal(formatRanges([]), "None");
  assert.deepEqual(resetCoverage([{status:"Invalid"}]), []);
});

test("reset coverage handles the maximum ledger without enumerating sequences", () => {
  const result = resetCoverage([{manifest:{reset_date:"2026-08-14", ledger_range:{first:2,last:4294967295}}}]);
  assert.equal(result[0].covered_ledger_count, 4294967294);
  assert.equal(result[0].assessed_through, 4294967295);
  assert.deepEqual(result[0].missing_ranges, []);
});

import {parseQuery, validateIndex, searchIndexes, readIndex, MAX_INDEX_BYTES} from "../../web/search/search.mjs";

const txHash = "ab".repeat(32);
const searchIndex = (reset, hashes = [txHash]) => ({
  schema:"stellar-testnet-search-v1", reset_date:reset,
  artifact_sha256:"cd".repeat(32), source_uri:"s3://example/" + reset,
  ledgers:[{sequence:2, transaction_hashes:[]}, {sequence:3, transaction_hashes:hashes}]
});

test("searches exact ledger sequences and hashes across resets, including empty ledgers", () => {
  const indexes = [searchIndex("2026-08-14"), searchIndex("2026-05-01")].map(validateIndex);
  assert.deepEqual(searchIndexes(indexes, "2").map(row => [row.reset, row.sequence, row.transactions]),
    [["2026-05-01", 2, 0], ["2026-08-14", 2, 0]]);
  assert.deepEqual(searchIndexes(indexes, txHash.toUpperCase()).map(row => row.sequence), [3, 3]);
  assert.equal(searchIndexes(indexes, "4").length, 0);
  assert.equal(searchIndexes(indexes, "ff".repeat(32)).length, 0);
  assert.equal(parseQuery("4294967295").sequence, 4294967295);
  assert.equal(parseQuery("1".repeat(64)).hash, "1".repeat(64));
  for (const query of ["1", "4294967296", "2e0", "ab", "-2", ""]) {
    assert.throws(() => parseQuery(query), /Enter a ledger/);
  }
});

test("invalid or incomplete index data cannot masquerade as searchable coverage", async () => {
  assert.throws(() => validateIndex(searchIndex("2026-02-30")), /metadata/);
  assert.throws(() => validateIndex(searchIndex("2026-08-14", ["short"])), /hash/);
  const index = searchIndex("2026-08-14");
  index.ledgers[1].sequence = 4;
  assert.throws(() => validateIndex(index), /ledger/);
  await assert.rejects(readIndex({size:MAX_INDEX_BYTES + 1}), /32 MiB/);
  const good = searchIndex("2026-08-14");
  assert.deepEqual(await readIndex(asFile(JSON.stringify(good))), good);
  await assert.rejects(readIndex(asFile('{"schema":1,"schema":2}')), /Duplicate/);
});

import {historicalDownload, shareDownload, readDownload} from "../../web/downloads.mjs";
import {readFileSync} from "node:fs";

test("historical links preserve reset, exact key, and compression suffix", () => {
  const key = "FFFFFFFF--0-127/FFFFFFFD--2-63.xdr.zstd";
  const older = historicalDownload("2025-06-18", key);
  const newer = historicalDownload("2025-08-14", key);
  assert.equal(older.url, "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/2025-06-18/" + key);
  assert.notEqual(older.url, newer.url);
  assert.deepEqual([older.first, older.last], [2, 63]);
  assert.equal(historicalDownload("2025-06-18", "fffffffd--2.xdr.zst").last, 2);
  assert.equal(historicalDownload("2025-06-18", "00000000--4294967295.xdr.zst").first, 4294967295);
});

test("historical links reject arbitrary destinations, traversal, and inconsistent key ranges", () => {
  for (const key of [
    "https://evil.example/FFFFFFFD--2.xdr.zst", "../FFFFFFFD--2.xdr.zst",
    "%2e%2e/FFFFFFFD--2.xdr.zst", "FFFFFFFD--2.xdr.zst?signature=secret",
    "FFFFFFFD--2.xdr.zst#fragment", "FFFFFFFD--2.xdr.zst\n",
    "FFFFFFFD--02.xdr.zst", "FFFFFFFD--2-1.xdr.zst", "FFFFFFFD--2-4294967296.xdr.zst",
    "FFFFFFFE--2.xdr.zst", "FFFFFFFF--0-1/FFFFFFFD--2.xdr.zst",
    "FFFFFFFE--0-63/FFFFFFFD--2.xdr.zst",
  ]) assert.throws(() => historicalDownload("2025-06-18", key), Error, key);
  assert.throws(() => historicalDownload("2025-02-30", "FFFFFFFD--2.xdr.zst"));
  assert.throws(() => historicalDownload("2025-06-18/../", "FFFFFFFD--2.xdr.zst"));
});

test("permanent reference round trips on a subpath and rejects ambiguous parameters", () => {
  const reset = "2025-06-18", key = "FFFFFFFF--0-127/FFFFFFFD--2-63.xdr.zst";
  const link = new URL(shareDownload("https://example.test/archive/downloads.html?old=1#fragment", reset, key));
  assert.equal(link.pathname, "/archive/downloads.html");
  assert.equal(link.hash, "");
  assert.deepEqual(readDownload(link.search), historicalDownload(reset, key));
  assert.equal(readDownload(""), null);
  for (const query of ["?reset=" + reset, link.search + "&reset=" + reset, link.search + "&url=https://evil.example"]) {
    assert.throws(() => readDownload(query));
  }
});

test("historical download page is linked from the browser workspace", () => {
  const index = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  const page = readFileSync(new URL("../../web/downloads.html", import.meta.url), "utf8");
  assert.match(index, /href="downloads\.html"/);
  assert.match(page, /src="download-page\.mjs"/);
  assert.match(page, /connect-src https:\/\/aws-public-blockchain\.s3\.amazonaws\.com;/);
  assert.match(page, /Availability is not guaranteed/);
});

import {inspectRecord} from "../../web/manifest.mjs";

test("catalog reports actual byte integrity separately from metadata and independent pins", async () => {
  const record = await make();
  const manifest = asFile(record.json);
  const unchecked = await inspectRecord(manifest);
  assert.equal(unchecked.verification, "Not checked — no matching export");
  assert.equal(unchecked.metadataPinned, false);
  assert.equal((await inspectRecord(manifest, [new File(["abc"], "other")])).verification,
    "Not checked — no matching export");
  assert.equal((await inspectRecord(manifest, [artifact, artifact])).verification,
    "Not checked — ambiguous export name");
  const matched = await inspectRecord(manifest, [artifact]);
  assert.equal(matched.verification, "SHA-256 matches manifest — unpinned");
  assert.equal(matched.artifactHash, record.manifest.artifact_sha256);
  assert.equal(matched.artifactPinned, false);
  assert.equal(matched.metadataPinned, false);
  for (const bytes of ["abd", "ab"]) {
    const failed = await inspectRecord(manifest, [new File([bytes], artifact.name)]);
    assert.equal(failed.verification, "Verification failed");
    assert.match(failed.verification_error, /differs/);
    assert.equal(failed.status, "Metadata format valid");
    assert.deepEqual(failed.manifest, record.manifest);
    assert.equal(Object.hasOwn(failed, "artifactHash"), false);
  }
  const invalid = await inspectRecord(asFile("{}"), [artifact]);
  assert.equal(invalid.verification, "Not checked — invalid manifest");
  assert.equal(Object.hasOwn(invalid, "manifest"), false);
});

test("search results never infer cryptographic verification from a recorded digest", () => {
  const [match] = searchIndexes([searchIndex("2026-08-14")], txHash);
  assert.equal(match.verification, "Not checked — index only");
  assert.equal(match.digest, "cd".repeat(32));
});

test("browser presents verification scope in catalog and search tables", () => {
  const index = readFileSync(new URL("../../web/local.html", import.meta.url), "utf8");
  const search = readFileSync(new URL("../../web/search.html", import.meta.url), "utf8");
  const app = readFileSync(new URL("../../web/app.mjs", import.meta.url), "utf8");
  assert.match(index, /id="catalog-artifacts"/);
  assert.match(index, /<th>Artifact byte integrity<\/th><th>Independent pins<\/th><th>Consensus authenticity<\/th>/);
  assert.match(app, /await inspectRecord\(file, artifacts\)/);
  assert.match(search, /<th>Cryptographic verification<\/th>/);
});

test("all public pages share accessible archive navigation and a responsive shell", () => {
  const routes = ["index.html","ledgers.html","transactions.html","operations.html","accounts.html","assets.html","contracts.html","resets.html","coverage.html","status.html","downloads.html","search.html","local.html"];
  const styles = readFileSync(new URL("../../web/style.css", import.meta.url), "utf8");
  let sharedNav;
  for (const route of routes) {
    const html = readFileSync(new URL("../../web/" + route, import.meta.url), "utf8");
    assert.match(html, /<meta name="viewport" content="width=device-width, initial-scale=1">/);
    assert.match(html, /<link rel="stylesheet" href="style.css">/);
    assert.match(html, /<a class="skip-link" href="#main-content">/);
    assert.match(html, /<main id="main-content" class="shell" tabindex="-1">/);
    assert.match(html, /<a class="brand" href="index.html">/);
    assert.match(html, /<footer class="site-footer">/);
    assert.match(html, ["index.html", "coverage.html", "resets.html", "status.html", "contracts.html", "search.html"].includes(route) ? /connect-src 'self';/ :
      route === "downloads.html" ? /connect-src https:\/\/aws-public-blockchain\.s3\.amazonaws\.com;/ : /connect-src 'none'/);
    const nav = html.match(/<nav class="site-nav" aria-label="Primary">([\s\S]*?)<\/nav>/)?.[1];
    assert.ok(nav, route);
    assert.deepEqual([...nav.matchAll(/href="([^"]+)"/g)].map(match => match[1]), routes);
    assert.equal([...nav.matchAll(/aria-current="page"/g)].length, 1);
    assert.ok(nav.includes('href="' + route + '" aria-current="page"'));
    const normalized = nav.replace(' aria-current="page"', "");
    sharedNav ??= normalized;
    assert.equal(normalized, sharedNav);
  }
  assert.match(styles, /\.site-nav\s*\{[^}]*flex-wrap:wrap/);
  assert.match(styles, /@media\(max-width:740px\)[\s\S]*?\.site-nav\s*\{[^}]*width:100%/);
  assert.match(styles, /\.skip-link:focus\s*\{/);
});

test("archive homepage exposes source evidence and working reset-qualified sample references without local files", () => {
  const home = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  const local = readFileSync(new URL("../../web/local.html", import.meta.url), "utf8");
  assert.match(home, /<h1>Explore Testnet ledger history\.<\/h1>/);
  assert.match(home, /inventory observed December 5, 2026/);
  assert.match(home, /not an independently hosted ledger mirror/);
  assert.match(home, /Hosted search is not yet available/);
  assert.doesNotMatch(home, /<input[^>]*type="file"/);
  assert.match(home, /<form class="global-search"/);
  assert.match(home, /src="archive\/count\.mjs"/);
  assert.match(home, /id="archived-reset-count"/);
  assert.match(home, /connect-src 'self'/);
  for (const page of ["downloads.html", "search.html", "local.html"]) {
    assert.ok(home.includes('href="' + page + '"'));
    assert.ok(readFileSync(new URL("../../web/" + page, import.meta.url), "utf8"));
  }
  const samples = Array.from(home.matchAll(/href="downloads\.html\?([^"]+)"/g),
    match => readDownload(match[1].replaceAll("&amp;", "&")));
  assert.deepEqual(samples.map(({reset, first, last}) => [reset, first, last]), [
    ["2025-12-17", 14926, 14926], ["2025-06-18", 983500, 983500]
  ]);
  assert.match(local, /href="index\.html"/);
  for (const id of ["capture", "verify", "catalog"]) assert.ok(local.includes('id="' + id + '"'));
  assert.match(local, /src="app\.mjs"/);
});

test("homepage timeline reflects the dated public reset inventory in chronological order", () => {
  const index = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  const inventory = readFileSync(new URL("../../research/galexie-reset-inventory.md", import.meta.url), "utf8");
  const expected = [...inventory.matchAll(/^\| (\d{4}-\d{2}-\d{2}) \|/gm)].map(match => match[1]);
  const list = index.match(/<ol class="reset-timeline" role="list">([\s\S]*?)<\/ol>/);
  assert.ok(list, "Timeline should be a semantic ordered list");
  const actual = [...list[1].matchAll(/<li><time datetime="(\d{4}-\d{2}-\d{2})">([^<]+)<\/time><\/li>/g)];
  assert.ok(expected.length > 0);
  assert.deepEqual(actual.map(match => match[1]), [...new Set(expected)].sort());
  for (const [, date, label] of actual) {
    assert.equal(label, new Date(date + "T00:00:00Z").toLocaleDateString("en-US", {
      month:"short", day:"numeric", year:"numeric", timeZone:"UTC"
    }));
  }
  const observed = inventory.match(/Observed (\d{4}-\d{2}-\d{2}) at/);
  assert.ok(observed);
  assert.ok(index.includes('<time datetime="' + observed[1] + '">'));
  assert.match(index, /not confirmed imports or a complete history of network resets/);
  assert.match(index, /spacing is not proportional to elapsed time/);
  assert.match(index, /research\/galexie-reset-inventory\.md/);
});

import {searchTarget, queryFromFragment} from "../../web/global-search.mjs";

test("global search validates and round-trips all four identifier types", () => {
  const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
  const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
  for (const [input, expected] of [[" 2 ", "2"], [txHash.toUpperCase(), txHash], [account, account], [contract, contract]]) {
    const target = searchTarget(input);
    assert.ok(target.startsWith("search.html#q="));
    assert.equal(queryFromFragment(target.split("#")[1]), expected);
  }
  for (const bad of [account.slice(0, -1) + "A", contract.toLowerCase(), "https://example.test", "S".repeat(56)]) {
    assert.throws(() => searchTarget(bad), /Enter a ledger/);
  }
  const old = searchIndex("2026-05-01");
  const current = searchIndex("2026-08-14");
  current.ledgers[0].account_addresses = [account];
  current.ledgers[1].contract_addresses = [contract];
  const indexes = [old, current].map(validateIndex);
  assert.deepEqual(searchIndexes(indexes, account).map(row => [row.reset, row.sequence, row.address]), [["2026-08-14", 2, account]]);
  assert.deepEqual(searchIndexes(indexes, contract).map(row => [row.reset, row.sequence, row.address]), [["2026-08-14", 3, contract]]);
  assert.equal(searchIndexes(indexes, txHash).length, 2);
  current.ledgers[0].account_addresses = [contract];
  assert.throws(() => validateIndex(current), /Invalid address/);
});

test("global search is available on every existing page", () => {
  for (const page of ["index.html","local.html","downloads.html","coverage.html","ledgers.html","transactions.html","accounts.html","assets.html","contracts.html","resets.html","search.html"]) {
    const html = readFileSync(new URL("../../web/" + page, import.meta.url), "utf8");
    assert.match(html, /role="search"/);
    assert.match(html, /type="search"/);
    assert.match(html, /form-action 'none'/);
  }
});
