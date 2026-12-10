import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {ledgerSorobanDetails} from "../../web/ledger/ledger-soroban.mjs";

const reset = "2025-06-18";
function index(source, resources, date = reset) {
  return {schema:"stellar-testnet-search-v1", reset_date:date, source_uri:source,
    artifact_sha256:"ab".repeat(32), ledgers:[{sequence:2, transaction_hashes:[],
      ...resources}]};
}

test("Soroban resource information preserves zero, full uint64, and observation identity", () => {
  const available = (bytes, count) => ({soroban_resources:{state:"available",
    live_state_bytes:bytes, evicted_key_count:count}});
  const indexes = [
    index("max", available("18446744073709551615", 3)),
    index("zero", available("0", 0)),
    index("unsupported", {soroban_resources:{state:"unsupported"}}),
    index("legacy", {}),
    index("other reset", available("12", 1), "2025-08-14")
  ].map(validateIndex);
  const observations = relatedRecord(indexes, reset, 2).observations;
  assert.deepEqual(observations.map(o => o.source), ["max", "zero", "unsupported", "legacy"]);
  assert.deepEqual(observations.map(o => ledgerSorobanDetails(o).map(row => row[1])), [
    ["18446744073709551615", 3], ["0", 0],
    Array(2).fill("Not exposed by this metadata version"),
    Array(2).fill("Unavailable in this index — regenerate from XDR")
  ]);
});

test("index rejects malformed or lossy Soroban resource values", () => {
  const good = {state:"available", live_state_bytes:"0", evicted_key_count:0};
  for (const bad of [null, [], {}, {state:"unsupported", live_state_bytes:"0"},
    {...good, state:"unknown"}, {...good, extra:true},
    ...[0, "", "01", "-1", "1.5", "18446744073709551616"].map(live_state_bytes =>
      ({...good, live_state_bytes})),
    ...[-1, 1.5, "0", 4294967296, null].map(evicted_key_count =>
      ({...good, evicted_key_count}))]) {
    assert.throws(() => validateIndex(index("bad", {soroban_resources:bad})),
      /Invalid Soroban resource/);
  }
});
