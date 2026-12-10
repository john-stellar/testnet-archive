import test from "node:test";
import assert from "node:assert/strict";
import {File} from "node:buffer";
import {webcrypto} from "node:crypto";
if (!globalThis.crypto) Object.defineProperty(globalThis, "crypto", {value:webcrypto});
import {capture, MAX_ARTIFACT, MAX_MANIFEST} from "../../web/manifest.mjs";
import {createVerificationEvidence} from "../../web/verification/verification-evidence.mjs";
import {verificationProvenance} from "../../web/verification/verification-provenance.mjs";

const artifact = new File(["abc"], "batch.xdr.zst");
async function fixture() {
  const record = await capture(artifact, "2025-06-18", "s3://example/batch", 2, 63);
  // Preserve noncanonical formatting instead of serializing parsed metadata.
  const raw = JSON.stringify(record.manifest) + "\n  \n";
  return {record, raw, manifest:new File([raw], "manifest.json")};
}

test("byte evidence ZIP preserves the exact verified bytes and report", async () => {
  const {record, raw, manifest} = await fixture();
  const evidence = await createVerificationEvidence(artifact, manifest, record.manifest.artifact_sha256);
  assert.equal(evidence.report.artifactPinned, true);
  assert.equal(evidence.report.metadataPinned, false);
  assert.match(evidence.report.scope, /no XDR decoding/);
  assert.deepEqual(evidence.report.verification_provenance, verificationProvenance());
  assert.equal(evidence.report.verification_provenance.algorithm, "sha256-manifest-byte-integrity-v1");
  const blob = evidence.packageBlob();
  assert.equal(blob.type, "application/zip");
  const zip = Buffer.from(await blob.arrayBuffer());
  assert.deepEqual(zip, Buffer.from(await evidence.packageBlob().arrayBuffer()));
  let offset = 0;
  const members = [];
  for (const [name, content] of [
    ["artifact.bin", "abc"],
    ["manifest.backref.json", raw],
    ["verification.json", JSON.stringify(evidence.report, null, 2) + "\n"]
  ]) {
    const start = offset;
    assert.equal(zip.readUInt32LE(offset), 0x04034b50);
    assert.equal(zip.readUInt16LE(offset + 8), 0);
    const crc = zip.readUInt32LE(offset + 14);
    const size = zip.readUInt32LE(offset + 18);
    assert.equal(size, zip.readUInt32LE(offset + 22));
    const length = zip.readUInt16LE(offset + 26);
    assert.equal(zip.readUInt16LE(offset + 28), 0);
    assert.equal(zip.subarray(offset + 30, offset + 30 + length).toString(), name);
    offset += 30 + length;
    assert.deepEqual(zip.subarray(offset, offset + size), Buffer.from(content));
    offset += size;
    members.push({name, start, size, crc});
  }
  assert.equal(members[0].crc, 0x352441c2); // known CRC-32 of abc
  const directoryStart = offset;
  for (const {name, start, size, crc} of members) {
    assert.equal(zip.readUInt32LE(offset), 0x02014b50);
    assert.equal(zip.readUInt32LE(offset + 16), crc);
    assert.equal(zip.readUInt32LE(offset + 20), size);
    assert.equal(zip.readUInt32LE(offset + 42), start);
    const length = zip.readUInt16LE(offset + 28);
    assert.equal(zip.subarray(offset + 46, offset + 46 + length).toString(), name);
    offset += 46 + length;
  }
  assert.equal(zip.readUInt32LE(offset), 0x06054b50);
  assert.equal(zip.readUInt16LE(offset + 10), 3);
  assert.equal(zip.readUInt32LE(offset + 12), offset - directoryStart);
  assert.equal(zip.readUInt32LE(offset + 16), directoryStart);
  assert.equal(zip.length, offset + 22);
});

test("evidence is unavailable when verification or limits fail", async () => {
  const {manifest} = await fixture();
  await assert.rejects(createVerificationEvidence(new File(["abd"], "batch"), manifest), /digest differs/);
  await assert.rejects(createVerificationEvidence(artifact, manifest, "0".repeat(64)), /does not match/);
  await assert.rejects(createVerificationEvidence(artifact, manifest, "", "0".repeat(64)), /does not match/);
  await assert.rejects(createVerificationEvidence({size:MAX_ARTIFACT + 1}, manifest), /browser limit/);
  await assert.rejects(createVerificationEvidence(artifact, {size:MAX_MANIFEST + 1}), /browser limit/);
});

test("browser provenance records available low-entropy versions without device data", () => {
  const info = verificationProvenance({userAgentData:{brands:[{brand:"Chromium",version:"140",extra:"ignored"}]},userAgent:"private"});
  assert.deepEqual(info.software_versions, {web_crypto:null,browser_reported:[{brand:"Chromium",version:"140"}]});
  assert.equal(info.verifier_version, "1");
  assert.equal(verificationProvenance({userAgent:"private"}).software_versions.browser_reported, null);
});
