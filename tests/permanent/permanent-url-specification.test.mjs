import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync, existsSync} from "node:fs";
import {ledgerDetailHref, parseLedgerDetail} from "../../web/ledger/ledger-reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "../../web/transaction/transaction-reference.mjs";
import {accountDetailHref, parseAccountDetail} from "../../web/account/account-reference.mjs";
import {contractDetailHref, parseContractDetail} from "../../web/contract/contract-reference.mjs";
import {contractEventHref, parseContractEvent} from "../../web/contract/contract-event-reference.mjs";
import {shareDownload, readDownload, historicalDownload, originalSourceObject, retainedDownloadHref} from "../../web/downloads.mjs";
import {assetDetailHref, parseAssetDetail} from "../../web/asset/asset-reference.mjs";
import {artifactDetailHref, parseArtifactDetail, artifactObservations} from "../../web/artifact/artifact-reference.mjs";

const specification = readFileSync(new URL("../../research/permanent/permanent-url-specification.md", import.meta.url), "utf8");
const origin = "https://testnet-archive-web.vercel.app/";
const reset = "2025-06-18", other = "2025-08-14";
const hash = "ab".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const key = "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst";
const pool = "ab".repeat(32);
const assets = [
  {reset,type:"native",code:"",issuer:"",id:""},
  {reset,type:"credit",code:"XLM",issuer:account,id:""},
  {reset,type:"pool",code:"",issuer:"",id:pool},
  {reset,type:"contract",code:"",issuer:"",id:contract}
];

test("published URL examples match the actual builders, parsers, and deployed pages", () => {
  const examples = [
    [ledgerDetailHref(reset, 2), parseLedgerDetail, {reset, sequence: 2}],
    [transactionDetailHref(reset, 2, hash.toUpperCase()), parseTransactionDetail, {reset, sequence: 2, hash}],
    [accountDetailHref(reset, account), parseAccountDetail, {reset, account}],
    [accountDetailHref(reset, muxed), parseAccountDetail, {reset, account: muxed}],
    [contractDetailHref(reset, contract), parseContractDetail, {reset, contract}],
    [contractEventHref(reset, 2, hash, 0, 0), parseContractEvent,
      {reset, sequence:2, hash, position:0, event:0}],
    [artifactDetailHref(reset, hash.toUpperCase()), parseArtifactDetail, {reset, digest:hash}],
    ...assets.map(reference => [assetDetailHref(reference),parseAssetDetail,reference])
  ];
  for (const [href, parse, expected] of examples) {
    assert.ok(specification.includes("`" + href + "`"), href);
    const url = new URL(href, origin);
    assert.equal(url.search, "");
    assert.ok(existsSync(new URL("../../web" + url.pathname, import.meta.url)));
    assert.deepEqual(parse(url.hash), expected);
    assert.equal(parse(url.hash.replace(reset, other)).reset, other);
  }
  const download = new URL(shareDownload(origin, reset, key));
  assert.ok(specification.includes("`" + download.pathname.slice(1) + download.search + "`"));
  assert.equal(download.hash, "");
  assert.ok(existsSync(new URL("../../web" + download.pathname, import.meta.url)));
  assert.equal(readDownload(download.search).key, key);
  assert.equal(readDownload(download.search.replace(reset, other)).reset, other);
});

test("permanent detail references cannot silently lose or duplicate their reset", () => {
  for (const [href, parse] of [
    [ledgerDetailHref(reset, 2), parseLedgerDetail],
    [transactionDetailHref(reset, 2, hash), parseTransactionDetail],
    [accountDetailHref(reset, account), parseAccountDetail],
    [contractDetailHref(reset, contract), parseContractDetail],
    [contractEventHref(reset, 2, hash, 0, 0), parseContractEvent],
    [artifactDetailHref(reset, hash), parseArtifactDetail],
    ...assets.map(reference => [assetDetailHref(reference),parseAssetDetail])
  ]) {
    const fragment = new URL(href, origin).hash;
    assert.throws(() => parse(fragment.replace("reset=" + reset + "&", "")));
    assert.throws(() => parse(fragment + "&reset=" + other));
  }
  const search = new URL(shareDownload(origin, reset, key)).search;
  assert.throws(() => readDownload(search.replace("reset=" + reset + "&", "")));
  assert.throws(() => readDownload(search + "&reset=" + other));
});


test("artifact SHA-256 links preserve reset scope and canonicalize digest case", () => {
  const href = artifactDetailHref(reset, hash.toUpperCase());
  assert.equal(href, "artifact.html#reset=" + reset + "&sha256=" + hash);
  assert.deepEqual(parseArtifactDetail("#reset=" + reset + "&sha256=" + hash.toUpperCase()),
    {reset, digest:hash});
  for (const invalid of [
    "", "#sha256=" + hash, "#reset=2025-02-30&sha256=" + hash,
    "#reset=" + reset + "&sha256=" + "g".repeat(64),
    "#reset=" + reset + "&sha256=" + hash + "&reset=" + other,
    "#reset=" + reset + "&sha256=" + hash + "&url=https://example.test",
    "#sha256=" + hash + "&reset=" + reset,
    "#reset=" + reset + "&sha256=" + hash + "%0a"
  ]) assert.throws(() => parseArtifactDetail(invalid), /Invalid content-addressed/);
  for (const digest of ["", "a".repeat(63), "z".repeat(64), null, 123]) {
    assert.throws(() => artifactDetailHref(reset, digest));
  }
  assert.throws(() => artifactDetailHref("2025-02-30", hash));
});

test("artifact lookup retains overlapping provenance without crossing resets", () => {
  const make = (date, source, digest = hash) => ({
    reset_date:date, artifact_sha256:digest, source_uri:source,
    ledgers:[{sequence:2}, {sequence:3}], manifest_sha256:"cd".repeat(32)
  });
  const indexes = [make(reset, "first"), make(reset, "second"),
    make(other, "foreign"), make(reset, "wrong", "ef".repeat(32))];
  assert.deepEqual(artifactObservations(indexes, reset, hash.toUpperCase()).map(x => x.source),
    ["first", "second"]);
  assert.equal(artifactObservations(indexes, other, hash).length, 1);
  assert.deepEqual(artifactObservations(indexes, reset, "00".repeat(32)), []);
  assert.throws(() => artifactObservations(indexes, reset, "short"));
  assert.throws(() => artifactObservations(null, reset, hash));
});

test("content-addressed route exposes provenance and unpinned byte verification", () => {
  const html = readFileSync(new URL("../../web/artifact.html", import.meta.url), "utf8");
  const page = readFileSync(new URL("../../web/artifact/artifact-detail-page.mjs", import.meta.url), "utf8");
  const nav = readFileSync(new URL("../../web/record/record-navigation.mjs", import.meta.url), "utf8");
  assert.match(html, /src="artifact\/artifact-detail-page\.mjs"/);
  assert.match(html, /No remote artifact lookup or download/);
  assert.match(page, /artifactObservations\(indexes, reset, digest\)/);
  assert.match(page, /appendCompressedArtifactCheck\(section, digest\)/);
  assert.match(page, /appendIndependentArtifactCheck\(section,/);
  assert.match(nav, /appendArtifactReference\(doc, details, reset, observation\.digest\)/);
  for (const path of ["ledger/ledger-detail-page.mjs", "transaction/transaction-detail-page.mjs"]) {
    const source = readFileSync(new URL("../../web/" + path, import.meta.url), "utf8");
    assert.match(source, /appendArtifactReference\(document, metadata, reset, observation\.digest\)/);
  }
});

test("permanent downloads exclude temporary provider signatures and page navigation state", () => {
  const signedPage = origin + "ledger.html?X-Amz-Signature=temporary&X-Amz-Expires=60"
    + "#reset=2025-08-14&ledger=42";
  const url = new URL(shareDownload(signedPage, reset, key));
  assert.equal(url.origin, new URL(origin).origin);
  assert.equal(url.pathname, "/downloads.html");
  assert.deepEqual([...url.searchParams], [["reset", reset], ["key", key]]);
  assert.equal(url.hash, "");
  assert.equal(readDownload(url.search).key, key);
  assert.doesNotMatch(url.href, /X-Amz-|Signature|Expires|credential/i);
  for (const page of ["file:///tmp/explorer.html", "javascript:alert(1)",
    "https://person:password@example.test/"]) {
    assert.throws(() => shareDownload(page, reset, key), /HTTP\(S\) explorer page/);
  }
});

// Checklist-0312: published references must survive future nested route layouts.
test("legacy historical download links retain their root route and exact identity", () => {
  const cases = [
    "FFFFFFFF--0-63/FFFFFFFD--2-3.xdr.zst",
    "ffffffff--0-63/fffffffd--2-3.xdr.zstd",
    "FFFFFFFD--2.xdr.zstd"
  ];
  for (const objectKey of cases) {
    const old = new URL("downloads.html", origin);
    old.search = new URLSearchParams({reset, key:objectKey}).toString();
    const expected = historicalDownload(reset, objectKey);
    assert.deepEqual(readDownload(old.search), expected);
    assert.equal(originalSourceObject(expected.url, reset, expected.first, expected.last),
      reset + "/" + objectKey);
    const nested = shareDownload(origin + "resets/" + reset + "/downloads?tab=history#results",
      reset, objectKey);
    const canonical = new URL(nested);
    assert.equal(canonical.pathname, "/downloads.html");
    assert.equal(canonical.search, old.search);
    assert.equal(canonical.hash, "");
    assert.equal(readDownload(canonical.search).url, expected.url);
    assert.equal(readDownload(old.search.replace("reset=" + reset, "reset=" + other)).reset, other);
  }
});

test("old download URLs accept reordered fields but reject ambiguous identities", () => {
  const reversed = "?key=" + encodeURIComponent(key) + "&reset=" + reset;
  assert.equal(readDownload(reversed).key, key);
  assert.equal(readDownload(reversed).reset, reset);
  for (const invalid of [
    reversed + "&key=" + encodeURIComponent(key),
    reversed + "&reset=" + other,
    reversed + "&extra=1",
    "?reset=" + reset,
    "?key=" + encodeURIComponent(key)
  ]) assert.throws(() => readDownload(invalid));
});


test("retained downloads preserve reset and key across nested routes without leaking temporary URLs", () => {
  const signedNested = origin + "resets/" + reset + "/downloads?X-Amz-Signature=temporary#section";
  const retained = new URL(retainedDownloadHref(signedNested, reset, key));
  assert.equal(retained.origin, new URL(origin).origin);
  assert.equal(retained.pathname, "/api/download");
  assert.equal(retained.hash, "");
  assert.deepEqual([...retained.searchParams], [["reset", reset], ["key", key]]);
  assert.equal(readDownload(retained.search).key, key);
  assert.doesNotMatch(retained.href, /X-Amz-|Signature|credential/i);
  assert.notEqual(retainedDownloadHref(origin, reset, key), retainedDownloadHref(origin, other, key));
  for (const page of ["file:///tmp/index.html", "javascript:alert(1)", "https://user:pass@example.test/"]) {
    assert.throws(() => retainedDownloadHref(page, reset, key), /HTTP\(S\) explorer page/);
  }
  assert.throws(() => retainedDownloadHref(origin, reset, "../object"), /exact relative/);
  assert.ok(specification.includes("api/download?reset={reset}&key={encoded-key}"));
});
