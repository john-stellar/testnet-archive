import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {archivedResetCount, showArchivedResetCount} from "../../web/archive/archive-count.mjs";

const catalog = resets => ({schema:"stellar-testnet-archive-catalog-v1", resets});

test("counts distinct imported reset dates, including an empty archive", () => {
  assert.equal(archivedResetCount(catalog([])), 0);
  assert.equal(archivedResetCount(catalog(["2025-06-18"])), 1);
  assert.equal(archivedResetCount(catalog(["2025-06-18", "2025-08-14", "2025-06-18"])), 2);
  for (const invalid of [null, {}, catalog(null), catalog(["2025-02-30"]), catalog([1])]) {
    assert.throws(() => archivedResetCount(invalid), /Invalid archive catalog/);
  }
});

test("landing metric renders loading, ready, empty, unavailable, and error states", async () => {
  const target = {textContent:"old value", dataset:{}};
  let resolve;
  const pending = showArchivedResetCount(target, (url, options) => {
    assert.equal(url.pathname.endsWith("/web/archive-catalog.json"), true);
    assert.ok(options.signal instanceof AbortSignal);
    return new Promise(done => { resolve = done; });
  });
  assert.equal(target.dataset.archiveState, "loading");
  assert.match(target.textContent, /Loading/);
  resolve({ok:true, json:async () => catalog(["2025-06-18", "2025-08-14"])});
  await pending;
  assert.equal(target.dataset.archiveState, "ready");
  assert.equal(target.textContent, "2");

  await showArchivedResetCount(target, async () => ({ok:true, json:async () => catalog([])}));
  assert.equal(target.dataset.archiveState, "empty");
  assert.match(target.textContent, /^0 — No archived resets/);

  for (const load of [async () => ({ok:false, status:404}),
    async () => ({ok:false, status:503}), async () => { throw new Error("offline"); },
    async () => ({ok:true, json:async () => { throw new DOMException("timed out", "TimeoutError"); }})]) {
    await showArchivedResetCount(target, load);
    assert.equal(target.dataset.archiveState, "unavailable");
    assert.match(target.textContent, /^Unavailable.*Reload to retry/);
  }

  for (const load of [async () => ({ok:false, status:500}),
    async () => ({ok:true, json:async () => ({})}),
    async () => ({ok:true, json:async () => { throw new SyntaxError("bad JSON"); }})]) {
    await showArchivedResetCount(target, load);
    assert.equal(target.dataset.archiveState, "error");
    assert.match(target.textContent, /^Error.*Reload to retry/);
  }
  await showArchivedResetCount(target, async () => ({ok:true, json:async () => catalog(["2025-06-18"])}));
  assert.equal(target.dataset.archiveState, "ready");
  assert.equal(target.textContent, "1");
});

test("public catalog is valid and the landing page exposes its count", () => {
  const read = path => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.ok(archivedResetCount(JSON.parse(read("../../web/archive-catalog.json"))) >= 0);
  const page = read("../../web/index.html");
  assert.match(page, /src="archive\/archive-count\.mjs"/);
  assert.match(page, /id="archived-reset-count"/);
  assert.match(page, /connect-src 'self'/);
});
