import {ledgerDetailHref, parseLedgerDetail} from "../ledger/ledger-reference.mjs";
import {historicalDownload} from "../downloads.mjs";

const DIGEST = /^[a-f0-9]{64}$/;
const TYPES = new Set(["artifact", "manifest", "checkpoint", "ledger-sequences", "header-hash"]);

// A source observation and its verification are separate identities. The
// original object key is exact and reset-relative; digests identify the
// particular evidence bytes, not an arbitrary replacement at that key.
export function provenanceDetailHref(reset, key, digest) {
  const params = new URLSearchParams();
  const object = historicalDownload(reset, key);
  if (typeof digest !== "string" || !DIGEST.test(digest)) {
    throw new Error("Enter a lowercase SHA-256 digest for this source observation.");
  }
  params.set("reset", object.reset);
  params.set("key", object.key);
  params.set("digest", digest);
  return "provenance.html#" + params.toString();
}

export function parseProvenanceDetail(fragment) {
  if (typeof fragment !== "string" || !fragment.startsWith("#")) {
    throw new Error("Invalid provenance reference.");
  }
  const params = new URLSearchParams(fragment.slice(1));
  const reset = params.get("reset"), key = params.get("key"), digest = params.get("digest");
  if (params.size !== 3 || provenanceDetailHref(reset, key, digest) !== "provenance.html" + fragment) {
    throw new Error("Invalid or noncanonical provenance reference.");
  }
  return {reset, key, digest};
}

// Verification is tied to the specific reset-scoped ledger and evidence
// method. An optional immutable digest distinguishes repeated assessments.
export function verificationDetailHref(reset, sequence, type, digest = null) {
  const ledger = ledgerDetailHref(reset, sequence);
  if (!TYPES.has(type) || (digest !== null && (typeof digest !== "string" || !DIGEST.test(digest)))) {
    throw new Error("Invalid verification evidence type or digest.");
  }
  return ledger.replace("ledger.html", "verification.html") + "&type=" + type +
    (digest === null ? "" : "&digest=" + digest);
}

export function parseVerificationDetail(fragment) {
  if (typeof fragment !== "string") throw new Error("Invalid verification reference.");
  const match = /^(#reset=[^&]+&ledger=[^&]+)&type=([^&]+)(?:&digest=([^&]+))?$/.exec(fragment);
  if (!match) throw new Error("Invalid verification reference.");
  const ledger = parseLedgerDetail(match[1]);
  const digest = match[3] ?? null;
  if (verificationDetailHref(ledger.reset, ledger.sequence, match[2], digest) !==
      "verification.html" + fragment) {
    throw new Error("Invalid or noncanonical verification reference.");
  }
  return {...ledger, type:match[2], digest};
}
