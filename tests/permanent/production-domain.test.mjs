import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";

const read = path => readFileSync(new URL("../../" + path, import.meta.url), "utf8");
const permanent = "https://testnet.wooten.link";
const legacy = "https://testnet-archive-web.vercel.app";

test("both deployment roots enforce host-only HTTPS transport policy", () => {
  const root = JSON.parse(read("vercel.json"));
  const web = JSON.parse(read("web/vercel.json"));
  assert.deepEqual(root, web);
  const headers = root.headers.find(rule => rule.source === "/:path*").headers;
  assert.equal(headers.find(header => header.key === "Strict-Transport-Security").value,
    "max-age=31536000");
  assert.ok(headers.some(header => header.key === "Content-Security-Policy"));
});

test("permanent and legacy origins retain the same record reference", () => {
  const spec = read("research/permanent/url-specification.md");
  const workflow = read(".github/workflows/public-interface.yml");
  assert.ok(read("README.md").includes(permanent + "/"));
  for (const origin of [permanent, legacy]) {
    assert.ok(spec.includes(origin + "/"));
    assert.ok(workflow.includes(origin));
  }
  for (const reference of [
    "ledger.html#reset=2025-06-18&ledger=2",
    "downloads.html?reset=2025-06-18&key=FFFFFFFF--0-63%2FFFFFFFFD--2-3.xdr.zst"
  ]) {
    const canonical = new URL(reference, permanent);
    const previous = new URL(reference, legacy);
    assert.equal(canonical.pathname + canonical.search + canonical.hash,
      previous.pathname + previous.search + previous.hash);
  }
});
