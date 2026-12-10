import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {accountBalanceRecord,balanceChangeDetails} from "../../web/account/account-balance-changes.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32), reset = "2025-06-18";
const row = {asset:{kind:"credit",code_hex:"55534400",issuer:account},entry_type:1,change:1,
  before:null,after:{balance:"9007199254740993",limit:"9223372036854775807",flags:1},
  scope:"operation",transaction_index:0,operation_index:0,upgrade_index:null,
  stream_index:1,change_index:2};
function index(date,source,detail) {
  return {schema:"stellar-testnet-search-v1",reset_date:date,source_uri:source,artifact_sha256:hash,
    ledgers:[{sequence:2,transaction_hashes:[hash],
      ...(detail === undefined ? {} : {account_balance_changes:detail})}]};
}
test("reset isolation, overlap, missing metadata, and exact balance display", () => {
  const detail = {[account]:{count:1,rows:[row]}};
  const indexes = [index(reset,"one",detail),index(reset,"two",detail),
    index(reset,"old"),index("2025-08-14","other",detail)].map(validateIndex);
  const record = accountBalanceRecord(indexes,reset,account);
  assert.equal(record.missing,1);
  assert.equal(record.count,2);
  assert.deepEqual(record.rows.map(r => r.source),["one","two"]);
  const values = balanceChangeDetails(record.rows[0]);
  assert.match(values[1],/Trustline · USD:/);
  assert.match(values[3],/Unknown/);
  assert.match(values[4],/900719925\.4740993.*922337203685\.4775807.*0x1/);
  assert.equal(accountBalanceRecord(indexes,reset,"MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG").muxed,true);
  assert.equal(accountBalanceRecord([validateIndex(index(reset,"empty",{}))],reset,account).missing,0);
});
test("reject malformed mutations, imprecise amounts, and incorrect positions", () => {
  for (const bad of [{...row,after:{...row.after,balance:9007199254740993}},
    {...row,transaction_index:1},{...row,change:2},{...row,scope:"unknown"}]) {
    assert.throws(() => validateIndex(index(reset,"bad",{[account]:{count:1,rows:[bad]}})),
      /Invalid account balance changes/);
  }
});
