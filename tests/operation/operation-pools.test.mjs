import assert from "node:assert/strict";
import test from "node:test";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {transferSummary} from "../../web/operation/operation-transfers.mjs";

const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const pool_id = "09".repeat(32);
const deposit = {source,pool_id,max_amount_a:"9223372036854775807",max_amount_b:"0",
  min_price:[1,3],max_price:[2147483647,7]};
const withdraw = {source,pool_id,shares:"9007199254740993",min_amount_a:"-1",min_amount_b:"10000000"};
const types = ["LIQUIDITY_POOL_DEPOSIT","BUMP_SEQUENCE","LIQUIDITY_POOL_WITHDRAW"];
const index = (operations, details) => ({schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
  source_uri:"source",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
    transaction_operations:{[hash]:operations},
    ...(details === undefined ? {} : {transaction_operation_transfers:{[hash]:details}})}]});

test("pool bounds and shares retain exact amounts, order, and rational prices", () => {
  const data = validateIndex(index(types,[deposit,null,withdraw]));
  const first = operationPage([data],null,1), next = operationPage([data],first.nextCursor,2);
  assert.deepEqual(first.rows[0].transfer,deposit);
  assert.ok(transferSummary(types[0],deposit).includes(pool_id));
  assert.match(transferSummary(types[0],deposit),/Deposit maximum asset A: 922337203685\.4775807; Deposit maximum asset B: 0\.0000000/);
  assert.match(transferSummary(types[0],deposit),/Minimum price \(A\/B\): 1\/3; Maximum price \(A\/B\): 2147483647\/7/);
  assert.equal(next.rows[0].transfer,null);
  assert.deepEqual(next.rows[1].transfer,withdraw);
  assert.match(transferSummary(types[2],withdraw),/Shares to redeem: 900719925\.4740993; Withdraw minimum asset A: -0\.0000001; Withdraw minimum asset B: 1\.0000000/);
  const malformed = {...deposit,min_price:[-2,0]};
  assert.match(transferSummary(types[0],validateIndex(index([types[0]],[malformed])).ledgers[0].transaction_operation_transfers[hash][0]),/-2\/0/);
  assert.match(transferSummary(types[0],operationPage([validateIndex(index([types[0]]))]).rows[0].transfer),/Unavailable/);
  assert.match(transferSummary(types[2],null),/Unavailable/);
});

test("invalid pool rows fail validation rather than imply execution", () => {
  for (const row of [{...deposit,pool_id:"09"},{...deposit,pool_id:"zz".repeat(32)},
    {...deposit,min_price:[1,2**31]},{...deposit,max_price:[1]},
    {...deposit,max_amount_a:1},{...deposit,max_amount_b:"9223372036854775808"},
    {...deposit,source:"invalid"},{...deposit,extra:true}]) {
    assert.throws(() => validateIndex(index([types[0]],[row])),/Invalid operation transfers/);
  }
  assert.throws(() => validateIndex(index([types[2]],[deposit])),/Invalid operation transfers/);
  assert.throws(() => validateIndex(index(["PAYMENT"],[withdraw])),/Invalid operation transfers/);
  assert.throws(() => validateIndex(index([types[2]],[{...withdraw,shares:"-0"}])),/Invalid operation transfers/);
  assert.throws(() => validateIndex(index(types,[deposit,withdraw])),/Invalid operation transfers/);
});
