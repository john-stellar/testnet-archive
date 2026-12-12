import {verify, MAX_ARTIFACT, MAX_MANIFEST} from "../manifest.mjs";
import {verificationProvenance} from "./provenance.mjs";

const encoder = new TextEncoder();
const crcTable = Uint32Array.from({length:256}, (_, value) => {
  for (let bit = 0; bit < 8; bit++) {
    value = (value >>> 1) ^ ((value & 1) ? 0xedb88320 : 0);
  }
  return value;
});

export function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = (crc >>> 8) ^ crcTable[(crc ^ byte) & 255];
  return (crc ^ 0xffffffff) >>> 0;
}

// A ZIP with stored members needs no compression dependency. All member names
// are fixed ASCII, and the existing local file limits keep offsets below 4 GiB.
export function storedZip(members) {
  const parts = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const [name, bytes] of members) {
    const filename = encoder.encode(name);
    const checksum = crc32(bytes);
    const local = new Uint8Array(30);
    const l = new DataView(local.buffer);
    l.setUint32(0, 0x04034b50, true);
    l.setUint16(4, 20, true);
    l.setUint16(12, 33, true); // 1980-01-01
    l.setUint32(14, checksum, true);
    l.setUint32(18, bytes.length, true);
    l.setUint32(22, bytes.length, true);
    l.setUint16(26, filename.length, true);

    const central = new Uint8Array(46);
    const c = new DataView(central.buffer);
    c.setUint32(0, 0x02014b50, true);
    c.setUint16(4, 20, true);
    c.setUint16(6, 20, true);
    c.setUint16(14, 33, true);
    c.setUint32(16, checksum, true);
    c.setUint32(20, bytes.length, true);
    c.setUint32(24, bytes.length, true);
    c.setUint16(28, filename.length, true);
    c.setUint32(42, offset, true);
    parts.push(local, filename, bytes);
    directory.push(central, filename);
    offset += local.length + filename.length + bytes.length;
    directorySize += central.length + filename.length;
  }
  const end = new Uint8Array(22);
  const e = new DataView(end.buffer);
  e.setUint32(0, 0x06054b50, true);
  e.setUint16(8, members.length, true);
  e.setUint16(10, members.length, true);
  e.setUint32(12, directorySize, true);
  e.setUint32(16, offset, true);
  return new Blob([...parts, ...directory, end], {type:"application/zip"});
}

async function snapshot(file, limit, label) {
  if (!file) throw new Error("Select a " + label + ".");
  if (file.size > limit) throw new Error(label + " exceeds the browser limit. Use the Python CLI for larger files.");
  const raw = await file.arrayBuffer();
  if (raw.byteLength !== file.size) throw new Error(label + " changed while reading.");
  // Verify and package the same privately held bytes, never reread the input.
  return {size:raw.byteLength, arrayBuffer:async () => raw};
}

export async function createVerificationEvidence(artifactFile, manifestFile, artifactPin = "", manifestPin = "") {
  const manifest = await snapshot(manifestFile, MAX_MANIFEST, "Manifest");
  const artifact = await snapshot(artifactFile, MAX_ARTIFACT, "Artifact");
  const result = await verify(artifact, manifest, artifactPin, manifestPin);
  const report = {
    schema:"stellar-testnet-verification-report-v1",
    verified_at_utc:new Date().toISOString(),
    scope:"Byte integrity only; no XDR decoding, ledger sequence, source, or consensus verification.",
    verification_provenance:verificationProvenance(),
    ...result
  };
  const reportBytes = encoder.encode(JSON.stringify(report, null, 2) + "\n");
  const members = [
    ["artifact.bin", new Uint8Array(await artifact.arrayBuffer())],
    ["manifest.backref.json", new Uint8Array(await manifest.arrayBuffer())],
    ["verification.json", reportBytes]
  ];
  return {report, packageBlob:() => storedZip(members)};
}
