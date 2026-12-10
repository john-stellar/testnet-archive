import assert from "node:assert/strict";
import test from "node:test";
import {existsSync, readFileSync} from "node:fs";
import {provenanceDetailHref, parseProvenanceDetail,
  verificationDetailHref, parseVerificationDetail} from "../web/provenance/provenance-reference.mjs";

const reset = "2025-06-18";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const digest = "ab".repeat(32);

test("source provenance is permanently scoped by reset, exact key, and artifact digest", () => {
  const href = provenanceDetailHref(reset, key, digest);
  assert.equal(href, "provenance.html#reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst&digest=" + digest);
  assert.deepEqual(parseProvenanceDetail(new URL(href, "https://example.org/").hash), {reset, key, digest});
  assert.notEqual(provenanceDetailHref("2025-08-14", key, digest), href);
  assert.ok(existsSync(new URL("../web/provenance.html", import.meta.url)));
  const html = readFileSync(new URL("../web/provenance.html", import.meta.url), "utf8");
  assert.match(html, /provenance-detail-page\.mjs/);
  assert.match(html, /connect-src 'none'/);
});

test("source routes reject ambiguous, noncanonical, and invalid evidence identifiers", () => {
  const href = provenanceDetailHref(reset, key, digest).slice("provenance.html".length);
  for (const value of ["", "#reset=" + reset, href + "&reset=" + reset,
    href.replace("digest=" + digest, "digest=" + digest.toUpperCase()),
    href.replace("2025-06-18", "2025-02-30"),
    href.replace("key=", "key=other%2F"),
    href.replace("%2F", "%2f"),
    href.replace("reset=", "extra=x&reset=")]) {
    assert.throws(() => parseProvenanceDetail(value), value);
  }
  assert.throws(() => provenanceDetailHref(reset, "../x", digest));
  assert.throws(() => provenanceDetailHref(reset, key, "not-a-hash"));
});

test("verification routes include method, reset, ledger, and optional immutable evidence digest", () => {
  const href = verificationDetailHref(reset, 2, "checkpoint", digest);
  assert.equal(href, "verification.html#reset=" + reset + "&ledger=2&type=checkpoint&digest=" + digest);
  assert.deepEqual(parseVerificationDetail(new URL(href, "https://example.org/").hash),
    {reset, sequence:2, type:"checkpoint", digest});
  assert.deepEqual(parseVerificationDetail(verificationDetailHref(reset, 4294967295, "ledger-sequences").slice("verification.html".length)),
    {reset, sequence:4294967295, type:"ledger-sequences", digest:null});
  assert.ok(existsSync(new URL("../web/verification.html", import.meta.url)));
  assert.match(readFileSync(new URL("../web/verification.html", import.meta.url), "utf8"), /verification-detail-page\.mjs/);
});

test("verification links fail closed for duplicates, unknown methods, and invalid ledgers or digests", () => {
  const href = verificationDetailHref(reset, 2, "header-hash", digest).slice("verification.html".length);
  for (const value of ["", href + "&type=artifact", href + "&digest=" + digest,
    href.replace("ledger=2", "ledger=02"), href.replace("ledger=2", "ledger=1"),
    href.replace("2025-06-18", "2025-02-30"), href.replace("header-hash", "other"),
    href.replace(digest, digest.toUpperCase()), href.replace("type=", "foo=x&type=")]) {
    assert.throws(() => parseVerificationDetail(value), value);
  }
  assert.throws(() => verificationDetailHref(reset, 2, "consensus"));
});

test("published contract documents the evidence routes and their limitations", () => {
  const spec = readFileSync(new URL("../research/permanent/permanent-url-specification.md", import.meta.url), "utf8");
  assert.ok(spec.includes("`" + provenanceDetailHref(reset, key, digest) + "`"));
  assert.ok(spec.includes("`" + verificationDetailHref(reset, 2, "checkpoint", digest) + "`"));
  for (const page of ["provenance", "verification"]) {
    const html = readFileSync(new URL("../web/" + page + ".html", import.meta.url), "utf8");
    assert.match(html, /not independently authenticated/i);
    assert.match(html, /not proof of consensus authenticity/i);
  }
});
