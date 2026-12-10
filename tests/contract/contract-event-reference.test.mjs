import assert from "node:assert/strict";
import test from "node:test";
import {existsSync} from "node:fs";
import {contractEventHref, parseContractEvent, contractEventObservations} from "../../web/contract/contract-event-reference.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const reset = "2025-06-18", other = "2025-08-14";
const hash = "ab".repeat(32), sibling = "cd".repeat(32);
const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const event = {address, event_index:3, type:1, source:"soroban", source_index:3,
  operation_index:null,stage:null,topics:[],data:{xdr_hex:"000000050020000000000001"}};
const reference = {reset,sequence:2,hash,position:1,event:3};

test("contract event links round-trip the original event and occurrence without ambiguity", () => {
  const href = contractEventHref(reset,2,hash.toUpperCase(),1,3);
  assert.equal(href, "contract-event.html#reset=" + reset + "&ledger=2&hash=" + hash +
    "&position=1&event=3");
  assert.ok(existsSync(new URL("../../web/contract-event.html",import.meta.url)));
  const fragment = href.slice(href.indexOf("#"));
  assert.deepEqual(parseContractEvent(fragment),reference);
  assert.equal(parseContractEvent(fragment.replace(reset,other)).reset,other);
  assert.equal(parseContractEvent(contractEventHref(reset,4294967295,hash,4294967295,4294967295).split("html")[1]).event,4294967295);
  for (const bad of [fragment+"\n",fragment+"&reset="+other,
    fragment.replace("position=1","position=01"),fragment.replace("event=3","event=03"),
    fragment.replace("event=3","event=-1"),fragment.replace("event=3","event=4294967296"),
    fragment.replace("position=1","position=4294967296"),
    fragment.replace(reset,"2025-02-30"),fragment.replace("&position=1",""),
    fragment.replace("event=3","diagnostic=3"),fragment.replace("&event=3","")]) {
    assert.throws(()=>parseContractEvent(bad));
  }
  for (const bad of [-1,4294967296,"3",null,0.5]) {
    assert.throws(()=>contractEventHref(reset,2,hash,0,bad));
    assert.throws(()=>contractEventHref(reset,2,hash,bad,0));
  }
});

test("event resolution keeps distinct sources, original indexes, and missing metadata", () => {
  const batch = (source,date,hashes,events,sequence=2) => validateIndex({
    schema:"stellar-testnet-search-v1",reset_date:date,source_uri:source,
    artifact_sha256:sibling,ledgers:[{sequence,transaction_hashes:hashes,
      contract_addresses:[address],
      ...(events === null ? {} : {transaction_contract_events:{[hash]:events}})}]
  });
  const records = contractEventObservations([
    batch("first",reset,[sibling,hash],[{...event,event_index:1},event]),
    batch("overlap",reset,[sibling,hash],[{...event,type:0}]),
    batch("legacy",reset,[sibling,hash],null),
    batch("missing",reset,[sibling,hash],[{...event,event_index:2}]),
    batch("wrong position",reset,[hash,sibling],[event]),
    // A repeated transaction hash may not have an unambiguous event projection.
    {reset_date:reset,source_uri:"duplicate",artifact_sha256:sibling,
      ledgers:[{sequence:2,transaction_hashes:[hash,hash]}]},
    batch("another reset",other,[sibling,hash],[event]),
    batch("another ledger",reset,[sibling,hash],[event],3)
  ],reference);
  assert.deepEqual(records.map(row=>[row.source,row.recorded?.type ?? null]),[
    ["first",1],["overlap",0],["legacy",null],["missing",null],
    ["wrong position",null],["duplicate",null]
  ]);
  assert.deepEqual(records.slice(2).map(row=>row.state),[
    "Contract event metadata unavailable in this index",
    "Original event index not present in this index",
    "Transaction position or hash does not match this index",
    "Ambiguous transaction hash in this index"
  ]);
  assert.deepEqual(contractEventObservations([],reference),[]);
  const duplicate = {...reference,position:0};
  assert.equal(contractEventObservations([{
    reset_date:reset,source_uri:"duplicate",artifact_sha256:sibling,
    ledgers:[{sequence:2,transaction_hashes:[hash,hash]}]
  }],duplicate)[0].state,"Ambiguous transaction hash in this index");
});
