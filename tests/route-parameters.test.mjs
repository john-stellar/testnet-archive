import assert from "node:assert/strict";
import test from "node:test";
import {routeReset,routeInteger,routeHash,routeAddress,routeFragment} from "../web/route-parameters.mjs";
import {ledgerDetailHref,parseLedgerDetail} from "../web/ledger/ledger-reference.mjs";
import {transactionDetailHref,parseTransactionDetail} from "../web/transaction/transaction-reference.mjs";
import {accountDetailHref,parseAccountDetail} from "../web/account/account-reference.mjs";
import {contractDetailHref,parseContractDetail} from "../web/contract/contract-reference.mjs";
import {operationDetailHref,parseOperationDetail} from "../web/operation/operation-reference.mjs";

const reset = "2025-06-18", hash = "AB".repeat(32);
const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";

test("route parameters validate exact bounds and canonical numeric spellings", () => {
  assert.equal(routeReset(reset),reset);
  assert.equal(routeInteger("4294967295"),4294967295);
  assert.equal(routeInteger(2,2),2);
  assert.equal(routeInteger("0"),0);
  for (const number of ["", "00", "02", "+2", "-1", "2.0", "2e0", " 2", "2 ", "2\n",
    "4294967296", "9007199254740993", true, null, undefined, {}, 1.5, Infinity]) {
    assert.throws(() => routeInteger(number),/Invalid route integer/);
  }
  for (const number of [0,1,"1"]) assert.throws(() => routeInteger(number,2));
  for (const date of ["2025-02-29","2024-02-30","0000-01-01","2025-6-18",42,null]) {
    assert.throws(() => routeReset(date));
  }
});

test("hash and address normalization retains exact identity", () => {
  assert.equal(routeHash(hash),hash.toLowerCase());
  assert.equal(routeAddress(account,"G"),account);
  assert.equal(routeAddress(contract,"C"),contract);
  for (const bad of [hash+"0",hash.slice(1),"zz".repeat(32),hash+"\n",null]) {
    assert.throws(() => routeHash(bad));
  }
  for (const bad of [account.toLowerCase()," "+account,account+" ",account.slice(0,-1)+"A",contract]) {
    assert.throws(() => routeAddress(bad,"G"));
  }
  assert.throws(() => routeAddress(account,"C"));
});

test("canonical ordered fragments reject ambiguous, encoded, and duplicate fields", () => {
  assert.deepEqual(routeFragment("#reset="+reset+"&ledger=2",["reset","ledger"]),{reset,ledger:"2"});
  for (const fragment of ["#reset="+reset+"&ledger=2&ledger=2",
    "#ledger=2&reset="+reset,"#reset="+reset+"&ledger=2&extra=1",
    "#reset="+reset+"&ledger=%32","#reset="+reset+"&ledger=2%0a",
    "#reset="+reset+"&ledger=2+3","#reset="+reset+"&ledger=2\n",
    "#reset="+reset+"&ledger=","#reset="+reset+"&ledger=2#spoof"]) {
    assert.throws(() => routeFragment(fragment,["reset","ledger"]));
  }
});

test("all published reference parsers reject identity ambiguity and normalize hashes", () => {
  const cases = [
    [ledgerDetailHref(reset,2),parseLedgerDetail,{reset,sequence:2}],
    [transactionDetailHref(reset,2,hash),parseTransactionDetail,{reset,sequence:2,hash:hash.toLowerCase()}],
    [accountDetailHref(reset,account),parseAccountDetail,{reset,account}],
    [contractDetailHref(reset,contract),parseContractDetail,{reset,contract}],
    [operationDetailHref(reset,2,hash,0,99),parseOperationDetail,
      {reset,sequence:2,hash:hash.toLowerCase(),position:0,operation:99}]
  ];
  for (const [href,parse,expected] of cases) {
    const fragment = href.slice(href.indexOf("#"));
    assert.deepEqual(parse(fragment),expected);
    assert.throws(() => parse(fragment+"&reset="+reset));
    assert.throws(() => parse(fragment.replace("reset="+reset,"reset=2025-02-30")));
    assert.throws(() => parse(fragment.replace("reset="+reset,"reset=%32"+reset.slice(1))));
  }
  const upper = operationDetailHref(reset,2,hash,0,0).replace(hash.toLowerCase(),hash);
  assert.equal(parseOperationDetail(upper.slice(upper.indexOf("#"))).hash,hash.toLowerCase());
});
