import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {displayObservation, maxObservationAge, readObservation, showObservation} from "../web/status/observation.mjs";

const stamp = "2026-01-01T00:00:00Z";
const now = Date.parse(stamp);
const snapshot = {schema:"stellar-testnet-service-status-v1", observed_at_utc:stamp,
  services:{explorer:"operational", catalog_api:"degraded", retained_downloads:"unavailable"}};
const parse = (value, time = now) => readObservation(JSON.stringify(value), time);

test("fresh states remain distinct and old observations cannot indicate current health", () => {
  const fresh = displayObservation({state:"ready", value:parse(snapshot, now + maxObservationAge)});
  assert.deepEqual(fresh.services, {explorer:"Operational", catalog_api:"Degraded", retained_downloads:"Unavailable"});
  const stale = displayObservation({state:"ready", value:parse(snapshot, now + maxObservationAge + 1)});
  assert.match(stale.message, /Stale observation/);
  assert.deepEqual(Object.values(stale.services), ["Unknown","Unknown","Unknown"]);
  assert.throws(() => parse(snapshot, now - 1));
});

test("service observations reject invalid dates, missing, unexpected, and duplicate fields", () => {
  for (const value of [
    null, {...snapshot, schema:"other"}, {...snapshot, observed_at_utc:"2026-02-30T00:00:00Z"},
    {...snapshot, services:{explorer:"operational"}},
    {...snapshot, services:{...snapshot.services, explorer:"healthy"}},
    {...snapshot, services:{...snapshot.services, private_api:"operational"}},
    {...snapshot, detail:"unexpected"}
  ]) assert.throws(() => parse(value));
  assert.throws(() => readObservation(JSON.stringify(snapshot).replace('"explorer":"operational"', '"explorer":"unknown","explorer":"operational"'), now));
});

test("fetches only same-origin publication without credentials or cache and fails closed", async () => {
  for (const [response, expected] of [
    [{ok:true,text:async () => JSON.stringify(snapshot)}, "ready"],
    [{ok:false,status:404}, "unavailable"],
    [{ok:true,text:async () => "invalid"}, "error"],
    [null,"unavailable"]
  ]) {
    const seen = [];
    const result = await showObservation(state => seen.push(state.state), async (url, options) => {
      assert.equal(url.pathname.endsWith("/web/service-status.json"), true);
      assert.equal(options.credentials,"omit");
      assert.equal(options.redirect,"error");
      assert.equal(options.cache,"no-store");
      assert.ok(options.signal);
      if (!response) throw new Error("offline");
      return response;
    }, () => now);
    assert.deepEqual(seen, ["loading", expected]);
    assert.equal(result.state, expected);
    if (expected !== "ready") assert.deepEqual(Object.values(displayObservation(result).services), ["Unknown","Unknown","Unknown"]);
  }
});

test("public pages cross-link coverage and service status, with unknown initial states", () => {
  const read = name => readFileSync(new URL("../web/" + name, import.meta.url), "utf8");
  assert.match(read("index.html"), /href="status.html"/);
  assert.match(read("coverage.html"), /href="status.html"/);
  const page = read("status.html");
  assert.match(page, /href="coverage.html"/);
  assert.equal([...page.matchAll(/data-service="[^"]+">Unknown</g)].length, 3);
});
