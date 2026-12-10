import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {rawOperationDetails} from "../../web/operation/operation-raw.mjs";

const hash = "ab".repeat(32);
const encode = hex => Buffer.from(hex,"hex").toString("base64");
// Synthetic future arm: the prefix is valid, but its opaque payload is
// deliberately uninterpreted; no current SDK claims to decode type 99.
const raw = {type_code:99,operation_xdr:encode("0000000000000063deadbeef")};
const explicit = {type_code:100,operation_xdr:encode("0000000100000000" + "11".repeat(32) + "00000064cafebabe")};
const muxed = {type_code:101,operation_xdr:encode("0000000100000100" + "22".repeat(40) + "0000006501020304")};
const types = ["FUTURE_OPERATION","PAYMENT","ANOTHER_FUTURE","FUTURE_MUXED"];
function index(vector, source = "source") {
  return {schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",source_uri:source,
    artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
      transaction_operations:{[hash]:types},
      ...(vector === undefined ? {} : {transaction_operation_raw:{[hash]:vector}})}]};
}

test("unknown operation bytes and numeric codes remain observation-local and filterable", () => {
  const current = validateIndex(index([raw,null,explicit,muxed]));
  const legacy = validateIndex(index(undefined,"legacy"));
  const first = operationPage([current,legacy],null,2);
  const second = operationPage([current,legacy],first.nextCursor,2);
  assert.deepEqual([...first.rows,...second.rows].map(r => r.rawOperation),[raw,null,explicit,muxed]);
  assert.deepEqual(rawOperationDetails(types[0],raw),{label:"Raw operation XDR (Base64) · type #99",xdr:raw.operation_xdr});
  assert.equal(rawOperationDetails("PAYMENT",null),null);
  assert.match(rawOperationDetails(types[0],null).label,/unavailable/);
  const filtered = operationPage([current,legacy],null,50,{type:"future_operation"});
  assert.deepEqual(filtered.rows.map(r => r.rawOperation),[raw,null]);
});

test("reject malformed transport, mismatched codes, and misaligned raw vectors", () => {
  for (const vector of [
    [raw], [null,raw,null,null], [{...raw,type_code:100},null,null,null],
    [{...raw,operation_xdr:"!!!!"},null,null,null],
    [{...raw,operation_xdr:encode("00000063")},null,null,null],
    [{...raw,operation_xdr:encode("0000000200000063")},null,null,null],
    [{...raw,operation_xdr:encode("000000010000010000000063")},null,null,null],
    [{...raw,type_code:0x80000000},null,null,null],
    [{...raw,operation_xdr:encode("0000000000000063").slice(0,-2)+"N="},null,null,null]
  ]) assert.throws(() => validateIndex(index(vector)),/Invalid raw operation XDR/);
  const future = index([raw,null,null,null]);
  future.ledgers[0].transaction_operation_raw["cd".repeat(32)] = [raw,null,null,null];
  assert.throws(() => validateIndex(future),/Invalid raw operation XDR/);
  const updated = index([null,{type_code:1,operation_xdr:encode("0000000000000001")},null,null]);
  validateIndex(updated); // A newer UI may recognize a type formerly considered unknown.
});
