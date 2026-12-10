import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {validateRecentImports, loadRecentImports} from "../../web/recent-imports.mjs";

test("recent imports preserve reset identity, timestamps, and empty activity", async () => {
  const first = {reset_date:"2026-08-14", sequence:2, captured_at_utc:"2026-10-03T12:00:00.000Z"};
  const second = {...first, reset_date:"2026-05-01", captured_at_utc:"2026-10-02T12:00:00.000Z"};
  const feed = {schema:"stellar-testnet-recent-imports-v1",
    ledgers:[{...first, transaction_count:1}, {...second, transaction_count:0}],
    transactions:[{...first, hash:"ab".repeat(32)}]};
  assert.deepEqual(validateRecentImports(feed), feed);
  assert.deepEqual(validateRecentImports({...feed, ledgers:[], transactions:[]}).ledgers, []);
  for (const invalid of [
    {...feed, ledgers:[feed.ledgers[1], feed.ledgers[0]]},
    {...feed, ledgers:[feed.ledgers[0], feed.ledgers[0]]},
    {...feed, ledgers:Array(11).fill(feed.ledgers[0])},
    {...feed, transactions:[{...first, hash:"bad"}]},
    {...feed, ledgers:[{...first, transaction_count:-1}]},
  ]) assert.throws(() => validateRecentImports(invalid));
  assert.deepEqual(await loadRecentImports(async (url, options) => {
    assert.equal(url, "./recent-imports.json");
    assert.equal(options.credentials, "omit");
    assert.equal(options.redirect, "error");
    return new Response(JSON.stringify(feed), {headers:{"content-type":"application/json"}});
  }), feed);
  await assert.rejects(loadRecentImports(async () => new Response("", {status:404})), /unavailable/);
  await assert.rejects(loadRecentImports(async () => new Response("<html>")), /content type/);
  const index = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
  assert.match(index, /src="recent-imports\.mjs"/);
  assert.match(index, /id="recent-ledgers"/);
  assert.match(index, /id="recent-transactions"/);
  assert.match(index, /connect-src 'self'/);
});
