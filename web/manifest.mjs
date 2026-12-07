export const SCHEMA = "stellar-testnet-backref-v1";
export const PASSPHRASE = "Test SDF Network ; September 2015";
export const SCOPE = "local byte integrity only; NOT consensus authenticity";
export const MAX_ARTIFACT = 128 * 1024 * 1024;
export const MAX_MANIFEST = 256 * 1024;
const encoder = new TextEncoder();

export async function sha256(bytes, subtle = globalThis.crypto?.subtle) {
  if (!subtle) throw new Error("Web Crypto requires a secure context. Open the local HTTP interface on 127.0.0.1.");
  const digest = await subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}

export function validDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
  const date = new Date(value + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

export function validCaptureTimestamp(stamp) {
  return !(typeof stamp !== "string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(stamp) || !validDate(stamp.slice(0,10)) || !Number.isFinite(Date.parse(stamp)));
}

export function validateBounds(first, last) {
  if (!Number.isInteger(first) || !Number.isInteger(last) || first < 2 || first > last || last > 4294967295) {
    throw new Error("Enter an ordered ledger range from 2 to 4294967295.");
  }
}

export function checkPin(value, actual, label) {
  if (value === "") return false;
  if (typeof value !== "string" || !/^[a-f0-9]{64}$/i.test(value)) throw new Error(label + " must be 64 hexadecimal characters.");
  if (value.toLowerCase() !== actual) throw new Error(label + " does not match.");
  return true;
}

// JSON.parse validates syntax; token scanning additionally rejects duplicate keys
// (including escaped aliases) and noninteger numeric literals in this v1 schema.
export function strictManifest(text) {
  const parsed = JSON.parse(text);
  const tokens = text.match(/"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|[{}\[\],:]/g) || [];
  const stack = [];
  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i];
    if (token === "{") stack.push(new Set());
    else if (token === "[") stack.push(null);
    else if (token === "}" || token === "]") stack.pop();
    else if (token.startsWith('"') && tokens[i + 1] === ":") {
      const keys = stack[stack.length - 1];
      const key = JSON.parse(token);
      if (keys.has(key)) throw new Error("Duplicate JSON key: " + key);
      keys.add(key);
    } else if (/^-?\d/.test(token) && !/^-?(0|[1-9]\d*)$/.test(token)) {
      throw new Error("Manifest numeric values must be integers.");
    }
  }
  return parsed;
}

function nonempty(value) {
  return typeof value === "string" && value.trim().length > 0;
}

export async function validateManifest(manifest) {
  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest) || manifest.schema !== SCHEMA) throw new Error("Unsupported manifest schema.");
  if (manifest.network_passphrase !== PASSPHRASE || manifest.network_id !== await sha256(encoder.encode(PASSPHRASE))) throw new Error("Manifest network identity mismatch.");
  if (manifest.verification_scope !== SCOPE) throw new Error("Unsupported verification scope.");
  if (!validDate(manifest.reset_date)) throw new Error("Invalid reset date.");
  validateBounds(manifest.ledger_range?.first, manifest.ledger_range?.last);
  if (!nonempty(manifest.source_uri) || !nonempty(manifest.artifact_name)) throw new Error("Missing source URI or artifact name.");
  const stamp = manifest.captured_at_utc;
  if (!validCaptureTimestamp(stamp)) throw new Error("Invalid UTC capture timestamp.");
  if (!Number.isSafeInteger(manifest.artifact_size_bytes) || manifest.artifact_size_bytes < 0) throw new Error("Invalid artifact size.");
  if (typeof manifest.artifact_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(manifest.artifact_sha256)) throw new Error("Invalid artifact SHA-256.");
  return manifest;
}

async function readLimited(file, limit, label) {
  if (!file) throw new Error("Select a " + label + ".");
  if (file.size > limit) throw new Error(label + " exceeds the browser limit. Use the Python CLI for larger files.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error(label + " changed while reading.");
  return bytes;
}

export async function capture(file, resetDate, sourceUri, first, last) {
  if (!validDate(resetDate)) throw new Error("Enter a valid reset date.");
  validateBounds(first, last);
  if (!nonempty(sourceUri)) throw new Error("Enter the original source URI.");
  const bytes = await readLimited(file, MAX_ARTIFACT, "Artifact");
  const manifest = {
    schema: SCHEMA, network_passphrase: PASSPHRASE,
    network_id: await sha256(encoder.encode(PASSPHRASE)),
    reset_date: resetDate, ledger_range: {first, last}, source_uri: sourceUri,
    artifact_name: file.name, artifact_size_bytes: bytes.byteLength,
    artifact_sha256: await sha256(bytes), captured_at_utc: new Date().toISOString(),
    verification_scope: SCOPE
  };
  await validateManifest(manifest);
  const json = JSON.stringify(manifest, null, 2) + "\n";
  return {manifest, json, manifestHash: await sha256(encoder.encode(json))};
}

export async function inspect(manifestFile, manifestPin = "") {
  const raw = await readLimited(manifestFile, MAX_MANIFEST, "Manifest");
  const manifestHash = await sha256(raw);
  const metadataPinned = checkPin(manifestPin, manifestHash, "Independent manifest hash");
  const text = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(raw);
  const manifest = await validateManifest(strictManifest(text));
  return {manifest, manifestHash, metadataPinned};
}

export async function verify(file, manifestFile, artifactPin = "", manifestPin = "") {
  const {manifest, manifestHash, metadataPinned} = await inspect(manifestFile, manifestPin);
  if (!file || file.size !== manifest.artifact_size_bytes) throw new Error("Artifact size differs from manifest.");
  const bytes = await readLimited(file, MAX_ARTIFACT, "Artifact");
  const artifactHash = await sha256(bytes);
  if (artifactHash !== manifest.artifact_sha256) throw new Error("Artifact digest differs from manifest.");
  const artifactPinned = checkPin(artifactPin, artifactHash, "Independent artifact hash");
  return {manifest, manifestHash, artifactHash, metadataPinned, artifactPinned};
}

/** Inspect a catalog record and, if an unambiguous local export is selected, check its bytes. */
export async function inspectRecord(manifestFile, artifacts = []) {
  let item;
  try {
    item = await inspect(manifestFile);
  } catch (error) {
    return {name:manifestFile.name, status:"Invalid", error:error.message,
      verification:"Not checked — invalid manifest"};
  }
  const row = {name:manifestFile.name, status:"Metadata format valid", ...item};
  const matches = artifacts.filter(file => file.name === item.manifest.artifact_name);
  if (!matches.length) return {...row, verification:"Not checked — no matching export"};
  if (matches.length !== 1) return {...row, verification:"Not checked — ambiguous export name"};
  try {
    const result = await verify(matches[0], manifestFile);
    return {...row, ...result, verification:"SHA-256 matches manifest — unpinned"};
  } catch (error) {
    return {...row, verification:"Verification failed", verification_error:error.message};
  }
}
