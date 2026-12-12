import assert from "node:assert/strict";
import test from "node:test";
import {readFile} from "node:fs/promises";
import {findPublishedContracts,loadPublishedContract,publishedArchiveUrl,validatePublishedCatalog} from "../../web/contract/published.mjs";

const contract = "CDGHLV3A4F2RY4IO26M4RAOVRGX2DVTZNVYUPZQ4GIQNAPGMT552KM5W", reset = "2025-12-18";
const other = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const catalog = JSON.parse(await readFile(new URL("../../web/contract-archives.json",import.meta.url),"utf8"));
const request = async url => new Response(await readFile(url));
test("discover the published evidence by address and exact reset and load without uploads", async () => {
  const entries = await findPublishedContracts(contract,"",request);
  assert.equal(entries.length,1);
  assert.equal(entries[0].reset,reset);
  assert.deepEqual(await findPublishedContracts(contract,"2025-08-14",request),[]);
  assert.deepEqual(await findPublishedContracts(other,"",request),[]);
  const bundle = await loadPublishedContract(entries[0],request);
  assert.equal(bundle.coverage.contract,contract);
  assert.equal(bundle.coverage.reset_date,reset);
  assert.equal(bundle.coverage.indexed_ledgers,66);
  assert.equal(bundle.storage.length,29);
  assert.ok(publishedArchiveUrl(entries[0]).pathname.endsWith("/"+reset+"/"+contract+".zip"));
});
test("reject duplicate identities, unbounded sizes, invalid reset and truncated downloads", async () => {
  const entry = catalog.archives[0];
  for (const archives of [[entry,entry],[{...entry,reset:"../bad"}],[{...entry,bytes:0}],[{...entry,bytes:2**30}]])
    assert.throws(() => validatePublishedCatalog({...catalog,archives}));
  await assert.rejects(loadPublishedContract(entry,async()=>new Response("truncated")),/size mismatch/);
  await assert.rejects(findPublishedContracts(contract,"",async()=>new Response("",{status:503})),/unavailable/);
});
