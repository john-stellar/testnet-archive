import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {accountMarketActivity,accountMarketDescription} from "../../web/account/account-market-activity.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
const otherMuxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAFNZG";
const reset = "2025-06-18", hash = "ab".repeat(32), pool_id = "09".repeat(32);
const amount = "9007199254740993";
const intent = {offer_id:"0",selling:"XLM",buying:"USD:"+account,amount_units:amount,price:[2,3]};
const seller = {kind:1,seller:account,offer_id:amount,sold:"XLM",sold_units:amount,bought:intent.buying,bought_units:"7"};
const pool = {kind:2,pool_id,sold:"XLM",sold_units:"10",bought:intent.buying,bought_units:"3"};
const result = {code:"MANAGE_SELL_OFFER_SUCCESS",effect:2,committed:true,remaining:null,claims:[seller,pool]};
const offer = {...intent,result};
const transfer = {source:muxed,pool_id,max_amount_a:amount,max_amount_b:"0",min_price:[1,3],max_price:[2,3]};
const applied = {outer:{code:0,name:"opINNER"},inner:{code:0,name:"LIQUIDITY_POOL_DEPOSIT_SUCCESS"},
  applied:true,effects:[]};
const trustline = {source:account,asset:{kind:"pool",pool_id},limit:amount,status:"success",
  changes:{count:0,rows:[]}};
const types = ["MANAGE_SELL_OFFER","MANAGE_SELL_OFFER","LIQUIDITY_POOL_DEPOSIT","CHANGE_TRUST","PAYMENT"];
const index = (source,date=reset,details={}) => validateIndex({
  schema:"stellar-testnet-search-v1",reset_date:date,source_uri:source,artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],...details}]
});
const details = {
  transaction_operations:{[hash]:types},
  transaction_operation_accounts:{[hash]:[[account,muxed],[],[account,muxed],[account],[account]]},
  transaction_operation_offers:{[hash]:[offer,{...intent,result:{...result,committed:false}},null,null,null]},
  transaction_operation_transfers:{[hash]:[null,null,transfer,null,null]},
  transaction_operation_results:{[hash]:[applied,applied,applied,applied,applied]},
  transaction_operation_trustlines:{[hash]:[null,null,null,trustline,null]}
};

test("account market activity retains reset, exact association, claim order and original quantities", () => {
  const data = [index("first",reset,details),index("overlap",reset,details),
    index("other","2025-08-14",details),index("legacy")];
  const activity = accountMarketActivity(data,reset,account);
  assert.equal(activity.indexCount,3);
  assert.equal(activity.incompleteLedgers,1);
  assert.deepEqual(activity.rows.map(row=>[row.source,row.kind,row.operation]),
    ["first","overlap"].flatMap(source=>[
      [source,"offer",0],[source,"claim",0],[source,"claim",0],[source,"claim",1],
      [source,"pool",2],[source,"pool-trustline",3]
    ]));
  const descriptions = activity.rows.slice(0,6).map(accountMarketDescription);
  assert.match(descriptions[0][1],/9007199254740993.*2 recorded claim/);
  assert.match(descriptions[1][0],/Exact seller.*claim 0/);
  assert.match(descriptions[1][1],/Committed trade claim.*9007199254740993/);
  assert.match(descriptions[2][0],/Pool claim in referenced offer/);
  assert.ok(descriptions[2][1].includes(pool_id));
  assert.match(descriptions[3][1],/Rolled-back claim \(not a committed trade\)/);
  assert.match(descriptions[4][1],/900719925\.4740993.*Applied/);
  assert.match(descriptions[5][1],/Pool shares .*Recorded operation success/);
  assert.ok(activity.rows.every(row=>row.reset===reset && row.hash===hash && row.digest===hash));
  const muxedRows = accountMarketActivity(data,reset,muxed).rows.filter(row=>row.source==="first");
  assert.deepEqual(muxedRows.map(row=>row.kind),["offer","claim","claim","pool"]);
  assert.equal(muxedRows[1].seller,false);
  assert.equal(accountMarketActivity(data,reset,otherMuxed).rows.length,0);
});

test("missing details are not proof of no market activity or committed participation", () => {
  const legacy = index("old",reset,{transaction_operations:{[hash]:["MANAGE_SELL_OFFER","LIQUIDITY_POOL_WITHDRAW"]},
    transaction_operation_accounts:{[hash]:[[account],[account]]}});
  const activity = accountMarketActivity([legacy],reset,account);
  assert.equal(activity.incompleteLedgers,1);
  assert.equal(activity.rows.length,2);
  for (const row of activity.rows) assert.match(accountMarketDescription(row)[1],/Unavailable/);
  const empty = index("empty",reset,{transaction_operations:{[hash]:["PAYMENT"]}});
  assert.deepEqual(accountMarketActivity([empty],reset,account),{rows:[],indexCount:1,incompleteLedgers:0});
  assert.throws(()=>accountMarketActivity([empty],reset,"bad"),/valid reset date/);
});
