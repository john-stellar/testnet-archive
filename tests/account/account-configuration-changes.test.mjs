import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {accountConfigurationRecord, configurationChangeSummary} from "../../web/account/account-configuration-changes.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const digest = "ab".repeat(32), reset = "2025-06-18";
const before = {flags:0, master_weight:1, low_threshold:1, med_threshold:2, high_threshold:3,
  home_domain_hex:"", inflation_destination:null, signers:[]};
const after = {...before, master_weight:0, signers:[{key_xdr:"00000000" + "11".repeat(32), weight:2}]};
const row = {address:account, transaction_hash:digest, scope:"operation", stream_index:2,
  operation_index:0, change_index:1, before, after};
const index = (date, rows, code = 0) => ({
  schema:"stellar-testnet-search-v1", reset_date:date, source_uri:"source", artifact_sha256:digest,
  ledgers:[{sequence:2, transaction_hashes:[digest], transaction_results:{[digest]:{
    code, name:code === 0 ? "txSUCCESS" : "txFAILED"}},
    ...(rows === undefined ? {} : {account_configuration_changes:rows})}]
});

test("reset-qualified recorded changes preserve signer weights and unavailable prior state", () => {
  const indexes = [index(reset,[row,{...row, change_index:2, before:null}]),
    index("2025-08-14",[row]), index(reset,undefined)].map(validateIndex);
  const record = accountConfigurationRecord(indexes,reset,account);
  assert.equal(record.missing,1);
  assert.equal(record.rows.length,2);
  assert.equal(record.rows[0].digest,digest);
  assert.match(configurationChangeSummary(record.rows[0]), /Master weight: 1 → 0/);
  assert.match(configurationChangeSummary(record.rows[0]), /weight 2/);
  assert.doesNotMatch(configurationChangeSummary(record.rows[0]), /Account flags/);
  assert.match(configurationChangeSummary(record.rows[1]), /prior unavailable/);
  assert.equal(accountConfigurationRecord(indexes,reset,muxed).muxed,true);
  assert.deepEqual(accountConfigurationRecord(indexes,"2025-12-01",account).rows,[]);
});

test("reject malformed and uncommitted configuration observations", () => {
  for (const bad of [{...row, address:muxed}, {...row, after:before},
    {...row, after:{...after, master_weight:256}}, {...row, transaction_hash:"cd".repeat(32)},
    {...row, after:{...after, signers:[{key_xdr:"bad", weight:2}]}}]) {
    assert.throws(() => validateIndex(index(reset,[bad])),/Invalid account configuration changes/);
  }
  assert.throws(() => validateIndex(index(reset,[row],-1)),/Invalid account configuration changes/);
  assert.throws(() => validateIndex(index(reset,[row,row])),/Invalid account configuration changes/);
});
