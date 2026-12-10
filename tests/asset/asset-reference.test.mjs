import test from "node:test";
import assert from "node:assert/strict";
import {assetDetailHref,parseAssetDetail,assetIdentity} from "../../web/asset/asset-reference.mjs";

const reset = "2025-06-18", issuer = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const contract = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4", pool = "ab".repeat(32);
const native = {reset,type:"native",code:"",issuer:"",id:""};
const issued = {...native,type:"credit",code:"XLM",issuer};

test("asset identity retains the reset, type, exact code, and issuer", () => {
  for (const reference of [native,issued,{...issued,code:"xlm"},{...issued,code:"LongAsset123"},
    {...native,type:"pool",id:pool},{...native,type:"contract",id:contract}]) {
    const href = assetDetailHref(reference);
    assert.deepEqual(parseAssetDetail(href.slice(href.indexOf("#"))),reference);
    assert.notEqual(href,assetDetailHref({...reference,reset:"2025-08-14"}));
  }
  assert.notEqual(assetDetailHref(native),assetDetailHref(issued));
  assert.notEqual(assetDetailHref(issued),assetDetailHref({...issued,code:"xlm"}));
  assert.equal(assetIdentity(issued).type,"Issued asset (alphanum4)");
  assert.equal(assetIdentity({...issued,code:"ABCDE"}).type,"Issued asset (alphanum12)");
  assert.equal(assetIdentity(native).issuer,null);
  assert.equal(assetIdentity({...native,type:"contract",id:contract}).code,null);
});

test("malformed, ambiguous, and noncanonical asset references are rejected", () => {
  for (const reference of [{...native,issuer},{...native,code:"XLM"},{...native,reset:"2025-02-30"},
    {...issued,code:"A-B"},{...issued,code:"ABC\n"},{...issued,code:"A".repeat(13)},{...issued,issuer:contract},
    {...issued,issuer:issuer.slice(0,-1)+"A"},{...issued,id:pool},
    {...native,type:"pool",id:pool.toUpperCase()},{...native,type:"pool",id:pool+"\n"},{...native,type:"contract",id:issuer},
    {...native,type:"unknown"}]) assert.throws(() => assetDetailHref(reference));
  const fragment = assetDetailHref(issued).split("asset.html")[1];
  for (const bad of ["",fragment+"&code=XLM",fragment+"&extra=1",fragment.replace("XLM","%58LM"),
    fragment.replace("&issuer=","&id="),fragment+"&id="]) assert.throws(() => parseAssetDetail(bad));
});

test("stable asset identifiers are canonical, distinct, and reset-qualified", () => {
  const examples = [
    [native,"asset.html#reset=2025-06-18&type=native"],
    [issued,"asset.html#reset=2025-06-18&type=credit&code=XLM&issuer=" + issuer],
    [{...issued,code:"xlm"},"asset.html#reset=2025-06-18&type=credit&code=xlm&issuer=" + issuer],
    [{...native,type:"pool",id:pool},"asset.html#reset=2025-06-18&type=pool&id=" + pool],
    [{...native,type:"contract",id:contract},"asset.html#reset=2025-06-18&type=contract&id=" + contract]
  ];
  assert.equal(new Set(examples.map(([reference]) => assetDetailHref(reference))).size,examples.length);
  for (const [reference,canonical] of examples) {
    const href = assetDetailHref(reference);
    assert.equal(href,canonical);
    const resolved = new URL(href,"https://testnet-archive-web.vercel.app/");
    assert.equal(resolved.search,"");
    assert.deepEqual(parseAssetDetail(resolved.hash),reference);
    assert.equal(assetDetailHref(parseAssetDetail(resolved.hash)),canonical);
    assert.notEqual(assetDetailHref({...reference,reset:"2025-08-14"}),href);
    assert.throws(() => parseAssetDetail(resolved.hash + "&reset=2025-08-14"));
    assert.throws(() => parseAssetDetail(resolved.hash.replace("reset=2025-06-18&","")));
  }
});

test("asset URL fragments reject misleading aliases and identifier variants", () => {
  const originals = [
    assetDetailHref(native),
    assetDetailHref(issued),
    assetDetailHref({...native,type:"pool",id:pool}),
    assetDetailHref({...native,type:"contract",id:contract})
  ];
  for (const href of originals) {
    const fragment = href.slice(href.indexOf("#"));
    assert.throws(() => parseAssetDetail(fragment + "&unexpected=1"));
    assert.throws(() => parseAssetDetail(fragment + "&type=native"));
    assert.throws(() => parseAssetDetail(fragment.replace("reset=","Reset=")));
    assert.throws(() => parseAssetDetail(fragment.replace("#reset=","#reset=%32")));
    assert.throws(() => parseAssetDetail(fragment.replace("#reset=","#type=native&reset=")));
  }
  const issuedHref = assetDetailHref(issued).split("asset.html")[1];
  assert.throws(() => parseAssetDetail(issuedHref.replace("&code=XLM","&code=xlm%20")));
  assert.throws(() => parseAssetDetail(issuedHref.replace("&issuer=","&issuer=%47")));
  assert.throws(() => parseAssetDetail(issuedHref.replace("&type=credit","&type=native")));
  const poolHref = assetDetailHref({...native,type:"pool",id:pool}).split("asset.html")[1];
  assert.throws(() => parseAssetDetail(poolHref.replace(pool,pool.toUpperCase())));
  assert.throws(() => parseAssetDetail(poolHref.replace("type=pool","type=credit")));
  assert.throws(() => parseAssetDetail("#reset=2025-06-18&type=native&code=XLM"));
});
