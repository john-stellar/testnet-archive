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

import {parseQuery, validateIndex, searchIndexes, readIndex, MAX_INDEX_BYTES} from "../web/search.mjs";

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
