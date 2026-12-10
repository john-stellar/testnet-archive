import assert from "node:assert/strict";
import test from "node:test";
import {assetActivityFilter, matchesAssetActivity} from "../../web/asset/asset-activity.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {validateIndex, indexesForReset} from "../../web/search/search.mjs";

const issuer = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const hash = "ab".repeat(32), pool = "cd".repeat(32), usd = "USD:" + issuer;
const native = {kind:"native"}, credit = {kind:"credit",code_hex:"55534400",issuer};
const payment = {source:issuer,destination:issuer,asset:credit,amount:"9007199254740993"};
const path = {source:issuer,destination:issuer,send_asset:native,dest_asset:native,
  send_amount:"100",dest_amount:"1",path:[credit]};
const claim = {kind:2,pool_id:pool,sold:usd,sold_units:"3",bought:"XLM",bought_units:"4"};
const offer = {offer_id:"0",selling:"XLM",buying:"EUR:" + issuer,amount_units:"5",price:[1,2],
  result:{code:"MANAGE_SELL_OFFER_SUCCESS",effect:2,remaining:null,claims:[claim],committed:false}};
const types = ["PAYMENT","PATH_PAYMENT_STRICT_SEND","MANAGE_SELL_OFFER","ACCOUNT_MERGE","PAYMENT"];
const merge = {source:issuer,destination:issuer};
function index(source, reset, details = true) {
  return validateIndex({schema:"stellar-testnet-search-v1",reset_date:reset,source_uri:source,
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:types},
      ...(details ? {transaction_operation_transfers:{[hash]:[payment,path,null,merge,null]},
        transaction_operation_offers:{[hash]:[null,null,offer,null,null]}} : {})}]});
}

test("asset matches preserve reset, source, operation order, and exact amounts", () => {
  const indexes = [index("a","2025-06-18"),index("old","2025-06-18",false),
    index("overlap","2025-06-18"),index("later","2025-12-18")];
  const selected = indexesForReset(indexes,"2025-06-18");
  let cursor = null;
  const seen = [];
  do {
    const page = operationPage(selected,cursor,2,{asset:usd});
    seen.push(...page.rows);
    cursor = page.nextCursor;
  } while (cursor);
  assert.deepEqual(seen.map(row => [row.source,row.operation]),
    [["a",0],["a",1],["a",2],["overlap",0],["overlap",1],["overlap",2]]);
  assert.equal(seen[0].transfer.amount,"9007199254740993");
  assert.equal(seen[2].offer.result.committed,false);
  assert.deepEqual(operationPage(selected,null,50,{asset:"XLM",type:"ACCOUNT_MERGE"}).rows.map(r => r.operation),[3,3]);
  assert.equal(operationPage(selected,null,50,{asset:"pool:" + pool}).rows.length,2);
  assert.equal(operationPage(selected,null,50,{asset:"usd:" + issuer}).rows.length,0);
  assert.equal(operationPage(selected,null,50,{asset:"XLM:" + issuer}).rows.length,0);
});

test("asset matching never guesses reserve assets or aliases noncanonical asset widths", () => {
  assert.equal(matchesAssetActivity("PAYMENT",{asset:{...credit,code_hex:"555344000000000000000000"}},null,usd),false);
  assert.equal(matchesAssetActivity("LIQUIDITY_POOL_DEPOSIT",{pool_id:pool},null,usd),false);
  assert.equal(matchesAssetActivity("LIQUIDITY_POOL_DEPOSIT",{pool_id:pool},null,"pool:"+pool),true);
  assert.equal(matchesAssetActivity("PAYMENT",null,null,"XLM"),false);
  for (const value of ["USD","xlm","USD:invalid","pool:abc","*:"+issuer]) {
    assert.throws(() => assetActivityFilter(value),/Enter XLM/);
  }
  assert.equal(assetActivityFilter(" "+usd+" "),usd);
});
