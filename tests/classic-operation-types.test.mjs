import test from "node:test";
import assert from "node:assert/strict";
import {decodeOperationType, operationTypeContext} from "../web/classic-operation-types.mjs";
import {operationPage} from "../web/operation/operation-listing.mjs";
import {validateIndex} from "../web/search/search.mjs";

test("every classic discriminant retains its canonical name and introduction boundary", () => {
  const names = [
    "CREATE_ACCOUNT", "PAYMENT", "PATH_PAYMENT_STRICT_RECEIVE", "MANAGE_SELL_OFFER",
    "CREATE_PASSIVE_SELL_OFFER", "SET_OPTIONS", "CHANGE_TRUST", "ALLOW_TRUST",
    "ACCOUNT_MERGE", "INFLATION", "MANAGE_DATA", "BUMP_SEQUENCE", "MANAGE_BUY_OFFER",
    "PATH_PAYMENT_STRICT_SEND", "CREATE_CLAIMABLE_BALANCE", "CLAIM_CLAIMABLE_BALANCE",
    "BEGIN_SPONSORING_FUTURE_RESERVES", "END_SPONSORING_FUTURE_RESERVES", "REVOKE_SPONSORSHIP",
    "CLAWBACK", "CLAWBACK_CLAIMABLE_BALANCE", "SET_TRUST_LINE_FLAGS",
    "LIQUIDITY_POOL_DEPOSIT", "LIQUIDITY_POOL_WITHDRAW"
  ];
  const versions = [0,0,0,0,0,0,0,0,0,0,2,10,11,12,14,14,14,14,14,17,17,17,18,18];
  for (const [code, name] of names.entries()) {
    const introduced = versions[code];
    assert.deepEqual(decodeOperationType(name, introduced), {
      family:"classic", code, introduced, retired:code === 9 ? 12 : null, availability:"recognized"
    });
    if (introduced) assert.equal(decodeOperationType(name,introduced - 1).availability,"before-introduction");
    assert.equal(decodeOperationType(name).availability,"unknown-protocol");
    assert.equal(decodeOperationType(name,0xffffffff).availability,code === 9 ? "retired" : "recognized");
  }
  assert.equal(decodeOperationType("INFLATION",11).availability,"recognized");
  assert.equal(decodeOperationType("INFLATION",12).availability,"retired");
  for (const [code,name] of ["INVOKE_HOST_FUNCTION","EXTEND_FOOTPRINT_TTL","RESTORE_FOOTPRINT"].entries()) {
    assert.deepEqual(decodeOperationType(name,20),{family:"soroban",code:24+code,availability:"not-classic"});
  }
  assert.deepEqual(decodeOperationType("FUTURE_OPERATION",30),{family:"unknown",code:null,availability:"unknown-type"});
  assert.match(operationTypeContext("PAYMENT"),/header protocol unavailable/);
  assert.match(operationTypeContext("LIQUIDITY_POOL_DEPOSIT",17),/introduced at 18/);
  assert.match(operationTypeContext("INFLATION",12),/retired at 12/);
  assert.match(operationTypeContext("FUTURE_OPERATION",30),/Unknown type/);
});

const hash = "ab".repeat(32);
function index(reset, source, version) {
  return {schema:"stellar-testnet-search-v1", reset_date:reset, source_uri:source, artifact_sha256:hash,
    ledgers:[{sequence:2, transaction_hashes:[hash], transaction_operations:{[hash]:["INFLATION"]},
      ...(version === undefined ? {} : {protocol_version:version})}]};
}

test("recorded protocol is observation-local, optional, exact, and bounded", () => {
  const indexes = [index("2025-06-18","old",11), index("2025-08-14","new",12),
    index("2025-08-14","legacy",undefined)].map(validateIndex);
  const first = operationPage(indexes,null,2), second = operationPage(indexes,first.nextCursor,2);
  const rows = [...first.rows,...second.rows];
  assert.deepEqual(rows.map(row => [row.source,row.type,row.protocolVersion,
    decodeOperationType(row.type,row.protocolVersion).availability]),
    [["new","INFLATION",12,"retired"],["legacy","INFLATION",null,"unknown-protocol"],
      ["old","INFLATION",11,"recognized"]]);
  for (const value of [null,-1,1.5,"12",true,0x100000000]) {
    assert.throws(() => validateIndex(index("2025-06-18","bad",value)),/Invalid ledger header parameter/);
    if (value !== null) assert.throws(() => decodeOperationType("PAYMENT",value),/Invalid recorded protocol/);
  }
  for (const value of [0,0xffffffff]) validateIndex(index("2025-06-18","valid",value));
});
