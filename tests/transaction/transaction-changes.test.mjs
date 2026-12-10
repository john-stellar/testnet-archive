import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionChangeDetails} from "../../web/transaction/transaction-changes.mjs";

const hash = "ab".repeat(32), reset = "2025-06-18";
const row = {scope:"fee_processing",operation_index:null,stream_index:0,change_index:1,
  change_type:1,key_type:9,key_xdr:"00000009" + "12".repeat(32)};
function index(source, details, date = reset) {
  return {schema:"stellar-testnet-search-v1", reset_date:date, source_uri:source,
    artifact_sha256:"cd".repeat(32), ledgers:[{sequence:2, transaction_hashes:[hash],
      ...(details === undefined ? {} : {transaction_state_changes:{[hash]:details}})}]};
}

test("state mutations preserve source, reset, positions and zero versus missing", () => {
  const indexes = [index("current",{count:1,rows:[row]}),index("empty",{count:0,rows:[]}),
    index("legacy"),index("other",{count:0,rows:[]},"2025-08-14")].map(validateIndex);
  const observations = relatedRecord(indexes,reset,2,hash).observations;
  assert.deepEqual(observations.map(o=>o.source),["current","empty","legacy"]);
  assert.match(transactionChangeDetails(observations[0].transactionChanges)[1][1],/Updated TTL/);
  assert.equal(transactionChangeDetails(observations[1].transactionChanges)[0][1],0);
  assert.match(transactionChangeDetails(observations[2].transactionChanges)[0][1],/Unavailable/);
});

test("bounded previews and oversized keys are explicit", () => {
  const rows = Array.from({length:100},(_,i)=>({...row,change_index:i}));
  const detail = {count:101,rows};
  validateIndex(index("preview",detail));
  assert.match(transactionChangeDetails(detail).at(-1)[1],/Showing 100 of 101/);
  const {key_xdr,...rest}=row;
  const large={count:1,rows:[{...rest,key_sha256:"12".repeat(32)}]};
  validateIndex(index("large",large));
  assert.match(transactionChangeDetails(large)[1][1],/Oversized ledger key SHA-256/);
});

test("reject invalid state mutations, prior-state records and ambiguous hashes", () => {
  for (const invalid of [{...row,scope:"upgrade"},{...row,change_type:3},
    {...row,operation_index:0},{...row,key_type:8},{...row,key_xdr:"bad"},
    {...row,key_sha256:"12".repeat(32)},{...row,stream_index:-1}]) {
    assert.throws(()=>validateIndex(index("bad",{count:1,rows:[invalid]})),/Invalid transaction state changes/);
  }
  for (const detail of [{count:2,rows:[row]},{count:2,rows:[row,row]},{count:-1,rows:[]}]) {
    assert.throws(()=>validateIndex(index("bad",detail)),/Invalid transaction state changes/);
  }
  const duplicate=index("duplicate",{count:1,rows:[row]});
  duplicate.ledgers[0].transaction_hashes.push(hash.toUpperCase());
  assert.throws(()=>validateIndex(duplicate),/Invalid transaction state changes/);
});
