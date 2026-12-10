import {validDate} from "../manifest.mjs";

const SHA256 = /^[0-9a-f]{64}$/;

// SHA-256 identifies exact compressed bytes. The reset scopes the historical
// observation; neither an index digest nor a URL proves the bytes are hosted.
export function artifactDetailHref(reset, digest) {
  if (!validDate(reset) || typeof digest !== "string" ||
      !/^[0-9a-f]{64}$/i.test(digest)) {
    throw new Error("Enter a valid Testnet reset date and artifact SHA-256.");
  }
  return "artifact.html#reset=" + reset + "&sha256=" + digest.toLowerCase();
}

export function parseArtifactDetail(fragment) {
  const match = /^#reset=(\d{4}-\d{2}-\d{2})&sha256=([0-9a-f]{64})$/i.exec(fragment);
  if (!match || match[0] !== fragment || !validDate(match[1])) {
    throw new Error("Invalid content-addressed artifact reference.");
  }
  return {reset:match[1], digest:match[2].toLowerCase()};
}

// Preserve every matching index observation rather than selecting one source.
// Digests are recorded claims until checked against original compressed bytes.
export function artifactObservations(indexes, reset, digest) {
  artifactDetailHref(reset, digest);
  if (!Array.isArray(indexes)) throw new Error("Select valid local search indexes.");
  return indexes.filter(index => index.reset_date === reset &&
    typeof index.artifact_sha256 === "string" &&
    SHA256.test(index.artifact_sha256.toLowerCase()) &&
    index.artifact_sha256.toLowerCase() === digest.toLowerCase()).map(index => ({
      reset, digest:digest.toLowerCase(), source:index.source_uri,
      manifestDigest:index.manifest_sha256 ?? null,
      capturedAt:index.captured_at_utc ?? null,
      first:index.ledgers[0]?.sequence ?? null,
      last:index.ledgers.at(-1)?.sequence ?? null
    }));
}
