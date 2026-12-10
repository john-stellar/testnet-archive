import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

import {formatTimestampBounds, loadTimestampBounds, showTimestampBounds} from "../../web/archive/archive-timestamps.mjs";

const timestampSummary = (earliest, latest) => ({
  schema: "stellar-testnet-archive-timestamps-v1",
  earliest_close_time: earliest, latest_close_time: latest
});

test("archive timestamp summary formats exact UTC bounds and distinguishes empty from epoch", () => {
  assert.deepEqual(formatTimestampBounds(timestampSummary(0, 86401)),
    {earliest: "1970-01-01T00:00:00Z", latest: "1970-01-02T00:00:01Z"});
  assert.deepEqual(formatTimestampBounds(timestampSummary(null, null)),
    {earliest: "No archived ledgers", latest: "No archived ledgers"});
  for (const pair of [[null, 5], [5, null], [6, 5], [-1, 5], ["1", 5], [1.5, 5], [0, 253402300800]]) {
    assert.throws(() => formatTimestampBounds(timestampSummary(...pair)), /Invalid/);
  }
  assert.throws(() => formatTimestampBounds({}), /Invalid/);
});

test("homepage loads same-origin archive bounds and handles missing or malformed summary", async () => {
  const earliest = {}, latest = {}, status = {};
  const good = async (url, options) => {
    assert.equal(url.pathname.endsWith("/archive-timestamps.json"), true);
    assert.equal(options.redirect, "error");
    return {ok: true, text: async () => JSON.stringify(timestampSummary(1, 2))};
  };
  await showTimestampBounds(earliest, latest, status, good);
  assert.equal(earliest.textContent, "1970-01-01T00:00:01Z");
  assert.equal(latest.textContent, "1970-01-01T00:00:02Z");
  for (const invalid of [async () => ({ok: false}), async () => ({ok: true, text: async () => "{}"}), async () => {throw Error("offline");}]) {
    await showTimestampBounds(earliest, latest, status, invalid);
    assert.equal(earliest.textContent, "Unavailable");
    assert.equal(latest.textContent, "Unavailable");
  }
  await assert.rejects(loadTimestampBounds(async () => ({ok: true, text: async () => " ".repeat(4097)})), /limit/);
  const page = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  assert.match(page, /src="archive\/archive-timestamps\.mjs"/);
  assert.match(page, /id="archive-earliest"/);
  assert.match(page, /id="archive-latest"/);
  assert.match(page, /connect-src 'self'/);
});
