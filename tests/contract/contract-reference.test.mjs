import test from "node:test";
import assert from "node:assert/strict";
import {contractDetailHref,parseContractDetail,contractRecord} from "../../web/contract/contract-reference.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const reset = "2025-06-18", other = "2025-08-14", digest = "ab".repeat(32);
const index = (date,source,ledgers) => validateIndex({schema:"stellar-testnet-search-v1",reset_date:date,
  source_uri:source,artifact_sha256:digest,ledgers:ledgers.map(([sequence,addresses]) => ({
    sequence,transaction_hashes:[digest],
    ...(addresses === undefined ? {} : {contract_addresses:addresses})}))});

test("canonical contract detail URLs require a reset and checksum-valid C address", () => {
  const href = contractDetailHref(reset,contract);
  assert.equal(href,"contract.html#reset=" + reset + "&contract=" + contract);
  assert.deepEqual(parseContractDetail(href.slice(href.indexOf("#"))),{reset,contract});
  for (const fragment of ["", "#contract="+contract, "#reset=2025-02-30&contract="+contract,
    "#reset="+reset+"&contract="+contract.slice(0,-1)+"A",
    "#reset="+reset+"&contract="+contract+"&reset="+other,
    "#reset="+reset+"&contract="+contract+"\n",
    "#reset="+reset+"&contract=GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"]) {
    assert.throws(() => parseContractDetail(fragment),/Invalid contract detail reference|valid reset date/);
  }
  for (const invalid of [null,3,undefined," "+contract,contract.toLowerCase()]) {
    assert.throws(() => contractDetailHref(reset,invalid),/valid reset date/);
  }
});

test("contract history is scoped by reset, not address alone, and preserves provenance", () => {
  const indexes = [
    index(reset,"first",[[2,[contract]],[3,undefined],[4,[]],[5,[contract]]]),
    index(other,"elsewhere",[[2,[contract]]]),
    index(reset,"overlap",[[2,[contract]]]),
    index(reset,"legacy",[[2,undefined]])
  ];
  const record = contractRecord(indexes,reset,contract);
  assert.equal(record.indexCount,3);
  assert.equal(record.missingAddressMetadata,2);
  assert.deepEqual(record.observations.map(row => [row.reset,row.sequence,row.source,row.digest,row.address]),
    [[reset,2,"first",digest,contract],[reset,2,"overlap",digest,contract],[reset,5,"first",digest,contract]]);
  assert.deepEqual(contractRecord(indexes,other,contract).observations.map(row => row.source),["elsewhere"]);
  assert.equal(contractRecord(indexes,"2025-12-18",contract).indexCount,0);
  assert.deepEqual(contractRecord([indexes[3]],reset,contract).observations,[]);
});
