import assert from "node:assert/strict";
import test from "node:test";
import {headerFieldRows} from "../../web/ledger/ledger-header-fields.mjs";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord, ledgerCommitmentDetails} from "../../web/record/record-navigation.mjs";

const fields = {
  bucket_list_hash: "AB".repeat(32), skip_list: Array.from({length:4}, (_, i) => String(i).repeat(64)),
  total_coins: "9223372036854775807", fee_pool: "-9223372036854775808",
  inflation_seq: 0, id_pool: "18446744073709551615", base_fee: 100,
  base_reserve: 5000000, max_tx_set_size: 4294967295
};
const index = (ledger, reset = "2025-06-18") => ({
  schema:"stellar-testnet-search-v1", reset_date:reset, artifact_sha256:"ef".repeat(32),
  source_uri:"local", ledgers:[{sequence:2, transaction_hashes:[], ...ledger}]
});

test("header observations retain exact integer values, ordered hashes, and missing data", () => {
  const first = validateIndex(index({header_fields:fields}));
  const legacy = validateIndex(index({}));
  const other = validateIndex(index({header_fields:{...fields, id_pool:"1"}}, "2025-08-14"));
  const record = relatedRecord([first, legacy, other], "2025-06-18", 2);
  const rows = Object.fromEntries(headerFieldRows(record.observations[0].headerFields));
  assert.equal(rows["Bucket-list hash"], "ab".repeat(32));
  assert.equal(rows["Skip-list hash 4"], "3".repeat(64));
  assert.equal(rows["Total coins (stroops)"], fields.total_coins);
  assert.equal(rows["Fee pool (stroops)"], fields.fee_pool);
  assert.equal(rows["ID pool"], fields.id_pool);
  assert.equal(rows["Inflation sequence"], "0");
  assert.equal(record.observations.length, 2);
  assert.match(headerFieldRows(record.observations[1].headerFields)[0][1], /Not recorded/);
});

test("malformed header observations fail closed", () => {
  for (const [key, value] of [
    ["bucket_list_hash", "a".repeat(64) + "\n"], ["skip_list", []],
    ["skip_list", ["a".repeat(64), null, "a".repeat(64), "a".repeat(64)]],
    ["total_coins", "9223372036854775808"], ["fee_pool", "-9223372036854775809"],
    ["id_pool", "18446744073709551616"], ["id_pool", "-1"], ["id_pool", 1],
    ["base_fee", 4294967296], ["base_reserve", -1], ["inflation_seq", 0.5],
    ["max_tx_set_size", "1"]
  ]) assert.throws(() => validateIndex(index({header_fields:{...fields, [key]:value}})), /Invalid additional/);
  for (const value of [null, [], {}]) assert.throws(() => validateIndex(index({header_fields:value})), /Invalid additional/);
});

test("shared header display reconciles legacy nested fees with top-level commitments", () => {
  const row = relatedRecord([validateIndex(index({header_fields:fields}))], "2025-06-18", 2).observations[0];
  const details = ledgerCommitmentDetails(row);
  assert.deepEqual(details.filter(([label]) => label === "Base fee (stroops)"), [["Base fee (stroops)", 100]]);
  assert.throws(() => validateIndex(index({header_fields:fields,base_fee:101})), /Invalid additional/);
});
