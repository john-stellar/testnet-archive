import test from "node:test";
import assert from "node:assert/strict";
import {File} from "node:buffer";
import {webcrypto} from "node:crypto";
if (!globalThis.crypto) Object.defineProperty(globalThis, "crypto", {value:webcrypto});
import {capture, verify, inspect, strictManifest, validDate, validateBounds, MAX_ARTIFACT, sha256} from "../web/manifest.mjs";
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

import {historicalDownload, shareDownload, readDownload} from "../web/downloads.mjs";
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
  const index = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  const page = readFileSync(new URL("../web/downloads.html", import.meta.url), "utf8");
  assert.match(index, /href="downloads\.html"/);
  assert.match(page, /src="download-page\.mjs"/);
  assert.match(page, /connect-src 'none'/);
  assert.match(page, /Availability is not guaranteed/);
});
