import assert from "node:assert/strict";
import test from "node:test";
import {readContractArchive} from "../../web/contract/archive.mjs";
import {storedZip} from "../../web/verification/evidence.mjs";
import {formatArchiveScope} from "../../web/contract/archive-view.mjs";

const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const reset = "2025-12-18";
const hash = "ab".repeat(32);
const members = {
  "coverage.json": {contract, reset_date:reset, network:"Stellar Testnet", indexed_ledgers:2, search_indexes:1},
  "stellar-expert/contract.json": {contract},
  "stellar-expert/storage.json": [{owner:contract, key:"AAAAFA==", value:"AAAAAQ==", durability:"instance"}],
  "stellar-expert/events.json": [],
  "stellar-expert/versions.json": [],
  "invocations.json": {["2/" + hash + "/0"]:["AAAAAQ=="]},
  "ledgers/2/ledger-2.search.json": {schema:"stellar-testnet-search-v1", reset_date:reset,
    source_uri:"s3://example.test/ledgers", artifact_sha256:hash, ledgers:[
      {sequence:2, transaction_hashes:[hash]}, {sequence:3, transaction_hashes:[]}
    ]}
};
const zip = contents => storedZip(Object.entries(contents).map(([name,json]) =>
  [name,new TextEncoder().encode(JSON.stringify(json))]));

test("load a multi-ledger contract ZIP and its offline snapshot", async () => {
  const archive = await readContractArchive(zip(members));
  assert.equal(archive.coverage.contract,contract);
  assert.equal(archive.storage.length,1);
  assert.deepEqual(archive.indexes[0].ledgers.map(ledger => ledger.sequence),[2,3]);
  assert.deepEqual(archive.invocations["2/" + hash + "/0"],["AAAAAQ=="]);
});

test("reject contract ZIPs with a wrong reset or damaged member", async () => {
  await assert.rejects(readContractArchive(zip({...members,
    "coverage.json": {...members["coverage.json"],reset_date:"2025-06-18"}
  })),/Invalid contract archive ZIP/);
  const bytes = new Uint8Array(await zip(members).arrayBuffer());
  bytes[14] ^= 1; // Corrupt the CRC of the first member.
  await assert.rejects(readContractArchive(new Blob([bytes])),/Invalid contract archive ZIP/);
});

test("format snapshot counts without treating missing coverage as zero", () => {
  assert.equal(formatArchiveScope({indexed_ledgers:1234,indexed_transactions:0}),
    "1,234 archived ledgers · 0 indexed transactions");
  assert.equal(formatArchiveScope({indexed_ledgers:2}),
    "2 archived ledgers · Indexed transactions: unavailable");
});
