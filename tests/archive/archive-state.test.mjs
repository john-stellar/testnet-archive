import test from "node:test";
import assert from "node:assert/strict";
import {loadArchiveState} from "../../web/archive/archive-state.mjs";

test("shared loader handles non-count data and clears prior data during reload", async () => {
  const events = [];
  const options = {
    parse: data => {
      if (!Array.isArray(data)) throw new Error("Expected array");
      return data;
    },
    isEmpty: data => data.length === 0,
    render: state => events.push(state)
  };
  const url = new URL("https://example.test/archive.json");
  const load = data => async () => ({ok:true, json:async () => data});
  await loadArchiveState(url, {...options, load:load(["row"])});
  await loadArchiveState(url, {...options, load:load([])});
  await loadArchiveState(url, {...options, load:load(null)});
  assert.deepEqual(events, [
    {state:"loading", value:undefined}, {state:"ready", value:["row"]},
    {state:"loading", value:undefined}, {state:"empty", value:[]},
    {state:"loading", value:undefined}, {state:"error", value:undefined}
  ]);
});
