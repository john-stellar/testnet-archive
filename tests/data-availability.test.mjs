import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {availabilityLabel, checkUpstream} from "../web/data-availability.mjs";

const reset = "2025-06-18", key = "FFFFFFFD--2.xdr.zst";
const now = () => new Date("2026-12-05T00:00:00Z");
test("upstream availability requires conclusive exact-object evidence", async () => {
  for (const [status, state] of [[200,"available"], [404,"unavailable"], [410,"unavailable"],
    [0,"unknown"], [403,"unknown"], [429,"unknown"], [500,"unknown"], [503,"unknown"]]) {
    const result = await checkUpstream(reset, key, async (url, options) => {
      assert.equal(url, "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/" + reset + "/" + key);
      assert.equal(options.method, "HEAD");
      assert.equal(options.credentials, "omit");
      assert.equal(options.redirect, "error");
      assert.equal(options.cache, "no-store");
      assert.ok(options.signal instanceof AbortSignal);
      return {status};
    }, now);
    assert.deepEqual(result, {state, checkedAt:now().toISOString()});
  }
  assert.equal((await checkUpstream(reset, key, async () => { throw Error("CORS"); }, now)).state, "unknown");
  await assert.rejects(checkUpstream(reset, "../" + key, async () => assert.fail("unexpected request"), now));
});

test("explorer distinguishes archive presence, upstream observations, and unknown coverage", () => {
  const read = name => readFileSync(new URL("../web/" + name, import.meta.url), "utf8");
  const home = read("index.html"), downloads = read("downloads.html"), search = read("search.html");
  for (const label of Object.values(availabilityLabel)) assert.ok(home.includes(label), label);
  assert.match(home, /<td>Unknown \/ not checked<\/td>/);
  assert.match(downloads, /id="check-upstream"/);
  assert.match(downloads, /Archive coverage: Not established for this exact export/);
  assert.match(downloads, /id="upstream-status" role="status" aria-live="polite"/);
  assert.match(search, /A missing match does not establish unavailable historical data/);
  assert.match(read("download-page.mjs"), /if \(token !== generation\) return/);
});
