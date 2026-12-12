import assert from "node:assert/strict";
import test from "node:test";
import {readContractArchive} from "../../web/contract/archive.mjs";
import {storedZip} from "../../web/verification/evidence.mjs";

const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4", reset = "2025-12-18";
const coverage = {contract,reset_date:reset,network:"Stellar Testnet",snapshot_source:"retained-xdr",
  indexed_ledgers:1,search_indexes:1,state_replay:{status:"available",first_ledger:4,last_ledger:4,
    complete_history:false,live_state_complete:false}};
const members = {"coverage.json":coverage,"archive/contract.json":{contract},
  "archive/storage.json":[], "archive/events.json":[], "archive/versions.json":[],
  "ledgers/4/ledger-4.search.json":{schema:"stellar-testnet-search-v1",reset_date:reset,
    source_uri:"s3://example",artifact_sha256:"ab".repeat(32),ledgers:[{sequence:4,transaction_hashes:[]}]}};
const zip = value => storedZip(Object.entries(value).map(([name,json])=>[name,new TextEncoder().encode(JSON.stringify(json))]));
test("open a source-only retained archive and preserve its partial state",async()=>{
  const archive = await readContractArchive(zip(members));
  assert.equal(archive.coverage.snapshot_source,"retained-xdr");
  assert.equal(archive.coverage.state_replay.complete_history,false);
  await assert.rejects(readContractArchive(zip({...members,"coverage.json":{...coverage,state_replay:{...coverage.state_replay,complete_history:true}}})),/Invalid contract archive/);
});
