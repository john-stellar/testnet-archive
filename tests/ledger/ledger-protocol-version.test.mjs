import assert from "node:assert/strict";
import test from "node:test";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const reset = "2025-06-18";
const index = (source, version, date = reset) => validateIndex({
  schema:"stellar-testnet-search-v1", reset_date:date,
  source_uri:"s3://example/" + source, artifact_sha256:"a".repeat(64),
  ledgers:[{sequence:2, transaction_hashes:[],
    ...(version === undefined ? {} : {protocol_version:version})}]
});

test("protocol versions preserve uint32 values and individual index observations", () => {
  const indexes = [index("zero", 0), index("upgrade", 23),
    index("maximum", 4294967295), index("legacy"), index("other", 30, "2025-12-18")];
  assert.deepEqual(relatedRecord(indexes, reset, 2).observations.map(
    item => item.protocolVersion), [0, 23, 4294967295, null]);
  assert.equal(relatedRecord(indexes, "2025-12-18", 2).observations[0].protocolVersion, 30);
});

test("unvalidated protocol values cannot be presented as ledger versions", () => {
  for (const value of [null, -1, 1.5, 4294967296, "23", true, {}, []]) {
    const malformed = index("malformed");
    malformed.ledgers[0].protocol_version = value;
    assert.equal(relatedRecord([malformed], reset, 2).observations[0].protocolVersion, null);
  }
});
