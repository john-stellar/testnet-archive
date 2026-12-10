import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {assetContractAddress,assetContractReference} from "../../web/asset/asset-contract.mjs";

const issuer = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const other = "GAAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQCAIBAEAQDZ7H";

test("Testnet SAC XDR derivation preserves native, code width, case, and issuer identity", async () => {
  assert.equal(await assetContractAddress("native"),"CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC");
  for (const [code,account,expected] of [
    ["USD",issuer,"CAO7EZZVZOFOKO77IWIASB4AZLHY2OERDJLUMM4SU63M3X26D7LWUSVI"],
    ["USD",other,"CAKS677HUPLBZC6626DS7RKWFMAAGVYGIT7QPYX3TZRDIP7JQ5N6EUFT"],
    ["usd",issuer,"CCB6H6CKQ4E7WXZSC6RYHGAQINICISXPHUMDJHMRWSCQV3A3IJJULVHT"],
    ["ABCDE",issuer,"CCHU5QCI4GLBAP6QWB3FXSWFVLAQZ5HHK5PQ4PDEQZ7LPSYZM3CYRQ2F"],
    ["ABCDEFGHIJKL",issuer,"CB2ENHLO4LYYY22XCWFQRSPMKGZ6TCOAQ3AHG2FQ6E3DRQ4JAQGKB25V"],
    ["XLM",issuer,"CAL6OBA2B3OFH5BR3KHAJNOHK3QCS7QCNFEGPLDIZMTS6WR4SHFRLYGK"]
  ]) assert.equal(await assetContractAddress("credit",code,account),expected);
});

test("historical links are reset-qualified even when the reserved address is identical", async () => {
  const a = await assetContractReference("2025-06-18","native");
  const b = await assetContractReference("2025-08-14","native");
  assert.equal(a.contract,b.contract);
  assert.equal(a.href,"contract.html#reset=2025-06-18&contract="+a.contract);
  assert.equal(b.href,"contract.html#reset=2025-08-14&contract="+a.contract);
  await assert.rejects(assetContractReference("2025-02-30","native"));
});

test("invalid and non-SAC identities are not guessed", async () => {
  for (const args of [["pool"],["contract"],["native","XLM",issuer],
    ["credit","",issuer],["credit","USD!",issuer],["credit","USD\n",issuer],
    ["credit","ABCDEFGHIJKLM",issuer],["credit","USD",issuer.slice(0,-1)+"A"],
    ["credit","USD"," "+issuer],["credit","USD","CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC"]]) {
    await assert.rejects(assetContractAddress(...args));
  }
});

test("asset lookup remains offline and labels derived addresses as unverified", () => {
  const html = readFileSync(new URL("../../web/assets.html",import.meta.url),"utf8");
  assert.match(html,/connect-src 'none'/);
  assert.match(html,/src="asset\/asset-contract-page\.mjs"/);
  assert.match(html,/Derivation does not establish deployment/);
  assert.match(html,/id="asset-contract-link" hidden/);
});
