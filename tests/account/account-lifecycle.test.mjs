import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {accountRecord} from "../../web/account/account-reference.mjs";
import {accountLifecycleSummary} from "../../web/account/account-lifecycle.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const digest = "ab".repeat(32), reset = "2025-06-18";
const row = {address:account,kind:"created",scope:"operation",transaction_index:0,
  operation_index:0,upgrade_index:null,stream_index:1,change_index:0};
const index = (date,source,lifecycle) => ({schema:"stellar-testnet-search-v1",reset_date:date,
  source_uri:source,artifact_sha256:digest,ledgers:[{sequence:2,transaction_hashes:[digest],
    account_addresses:[account],muxed_account_addresses:[muxed],
    ...(lifecycle === undefined ? {} : {account_lifecycle:lifecycle})}]});

test("account lifecycle distinguishes recorded changes, empty coverage, legacy data, and resets", () => {
  const indexes = [index(reset,"observed",[row,{...row,kind:"removed",change_index:1}]),
    index(reset,"empty",[]),index(reset,"legacy"),index("2025-08-14","other",[row])].map(validateIndex);
  const record = accountRecord(indexes,reset,account);
  assert.equal(record.missingLifecycleMetadata,1);
  assert.equal(record.observations.length,3);
  assert.match(accountLifecycleSummary(record.observations[0].lifecycle,account),/Account created.*Account deleted/);
  assert.match(accountLifecycleSummary(record.observations[0].lifecycle,account),new RegExp(digest));
  assert.match(accountLifecycleSummary(record.observations[1].lifecycle,account),/No recorded/);
  assert.match(accountLifecycleSummary(record.observations[2].lifecycle,account),/unavailable/);
  assert.match(accountLifecycleSummary(accountRecord(indexes,reset,muxed).observations[0].lifecycle,muxed),/Not applicable/);
});

test("malformed lifecycle records fail closed", () => {
  for (const bad of [{...row,address:muxed},{...row,kind:"updated"},{...row,transaction_index:1},
    {...row,operation_index:null},{...row,upgrade_index:0}]) {
    assert.throws(() => validateIndex(index(reset,"bad",[bad])),/Invalid account lifecycle/);
  }
  assert.throws(() => validateIndex(index(reset,"bad",[row,row])),/Invalid account lifecycle/);
});
