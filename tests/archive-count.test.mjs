import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {archivedResetCount, showArchivedResetCount} from "../web/archive-count.mjs";

const catalog = resets => ({schema:"stellar-testnet-archive-catalog-v1", resets});

test("counts distinct imported reset dates, including an empty archive", () => {
  assert.equal(archivedResetCount(catalog([])), 0);
  assert.equal(archivedResetCount(catalog(["2025-06-18"])), 1);
  assert.equal(archivedResetCount(catalog(["2025-06-18", "2025-08-14", "2025-06-18"])), 2);
  for (const invalid of [null, {}, catalog(null), catalog(["2025-02-30"]), catalog([1])]) {
    assert.throws(() => archivedResetCount(invalid), /Invalid archive catalog/);
  }
});

test("landing metric distinguishes an empty catalog from unavailable data", async () => {
  const target = {textContent:"Loading…"};
  await showArchivedResetCount(target, async url => {
    assert.equal(url.pathname.endsWith("/web/archive-catalog.json"), true);
    return {ok:true, json:async () => catalog(["2025-06-18", "2025-08-14"])};
  });
  assert.equal(target.textContent, "2");
  await showArchivedResetCount(target, async () => ({ok:true, json:async () => catalog([])}));
  assert.equal(target.textContent, "0");
  for (const load of [async () => ({ok:false}), async () => { throw new Error("offline"); },
    async () => ({ok:true, json:async () => ({})})]) {
    await showArchivedResetCount(target, load);
    assert.equal(target.textContent, "Unavailable");
  }
});

test("public catalog is valid and the landing page exposes its count", () => {
  const read = path => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.ok(archivedResetCount(JSON.parse(read("../web/archive-catalog.json"))) >= 0);
  const page = read("../web/index.html");
  assert.match(page, /src="archive-count\.mjs"/);
  assert.match(page, /id="archived-reset-count"/);
  assert.match(page, /connect-src 'self'/);
});
