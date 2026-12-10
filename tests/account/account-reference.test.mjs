import test from "node:test";
import assert from "node:assert/strict";
import {accountDetailHref,parseAccountDetail,accountRecord,accountCoverageMessage,accountTransactions} from "../../web/account/account-reference.mjs";
import {validateIndex} from "../../web/search/search.mjs";

const account = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const reset = "2025-06-18", other = "2025-08-14", digest = "ab".repeat(32);
const index = (date,source,ledgers) => validateIndex({schema:"stellar-testnet-search-v1",reset_date:date,
  source_uri:source,artifact_sha256:digest,ledgers:ledgers.map(([sequence,addresses]) => ({
    sequence,transaction_hashes:[digest],
    ...(addresses === undefined ? {} : {account_addresses:addresses})}))});

test("canonical account detail URLs require a reset and checksum-valid G address", () => {
  const href = accountDetailHref(reset,account);
  assert.equal(href,"account.html#reset=" + reset + "&account=" + account);
  assert.deepEqual(parseAccountDetail(href.slice(href.indexOf("#"))),{reset,account});
  for (const fragment of ["", "#account="+account, "#reset=2025-02-30&account="+account,
    "#reset="+reset+"&account="+account.slice(0,-1)+"A",
    "#reset="+reset+"&account="+account+"&reset="+other,
    "#reset="+reset+"&account="+account+"\n",
    "#reset="+reset+"&account=CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4"]) {
    assert.throws(() => parseAccountDetail(fragment),/Invalid account detail reference|valid reset date/);
  }
  for (const invalid of [null,3,undefined," "+account,account.toLowerCase()]) {
    assert.throws(() => accountDetailHref(reset,invalid),/valid reset date/);
  }
});

test("account history is scoped by reset, not address alone, and preserves provenance", () => {
  const indexes = [
    index(reset,"first",[[2,[account]],[3,undefined],[4,[]],[5,[account]]]),
    index(other,"elsewhere",[[2,[account]]]),
    index(reset,"overlap",[[2,[account]]]),
    index(reset,"legacy",[[2,undefined]])
  ];
  const record = accountRecord(indexes,reset,account);
  assert.equal(record.indexCount,3);
  assert.equal(record.missingAddressMetadata,2);
  assert.deepEqual(record.observations.map(row => [row.reset,row.sequence,row.source,row.digest,row.address]),
    [[reset,2,"first",digest,account],[reset,2,"overlap",digest,account],[reset,5,"first",digest,account]]);
  assert.deepEqual(accountRecord(indexes,other,account).observations.map(row => row.source),["elsewhere"]);
  assert.equal(accountRecord(indexes,"2025-12-18",account).indexCount,0);
  assert.deepEqual(accountRecord([indexes[3]],reset,account).observations,[]);
});

test("muxed detail links and records preserve the exact indexed address kind", () => {
  const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
  const different = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAFNZG";
  const indexWithMuxed = (date, addresses) => validateIndex({schema:"stellar-testnet-search-v1",
    reset_date:date, source_uri:"muxed", artifact_sha256:digest, ledgers:[{sequence:2,
      transaction_hashes:[], account_addresses:[account], muxed_account_addresses:addresses}]});
  const indexes = [indexWithMuxed(reset,[muxed]),indexWithMuxed(other,[different]),
    index(reset,"classic-only",[[2,[account]]])];
  const href = accountDetailHref(reset,muxed);
  assert.deepEqual(parseAccountDetail(href.slice(href.indexOf("#"))),{reset,account:muxed});
  assert.equal(accountRecord(indexes,reset,muxed).observations.length,1);
  assert.equal(accountRecord(indexes,reset,muxed).missingAddressMetadata,1);
  assert.equal(accountRecord(indexes,other,muxed).observations.length,0);
  assert.equal(accountRecord(indexes,reset,different).observations.length,0);
  assert.equal(accountRecord(indexes,reset,account).observations.length,2);
});

test("coverage distinguishes unavailable, partial, gaps, and overlapping metadata", () => {
  const selected = [
    index(reset,"legacy",[[2,undefined],[3,undefined],[4,undefined]]),
    index(reset,"overlap",[[3,[]],[4,[account]]]),
    index(reset,"later",[[7,[]]]),
    index(other,"other",[[5,[account]],[6,[account]]])
  ];
  const coverage = accountRecord(selected,reset,account).coverage;
  assert.deepEqual(coverage,{status:"partial",first:2,last:7,indexedLedgers:4,
    searchableLedgers:3,missingLedgers:1,gaps:2});
  assert.match(accountCoverageMessage(coverage),/^Partial history/);
  assert.match(accountCoverageMessage(coverage),/2 ledger\(s\).*absent/);
  assert.match(accountCoverageMessage(coverage),/1 indexed ledger\(s\).*no address metadata/);
  const legacy = accountRecord([selected[0]],reset,account).coverage;
  assert.equal(legacy.status,"unavailable");
  assert.match(accountCoverageMessage(legacy),/^History unavailable/);
  const none = accountRecord(selected,"2025-12-18",account).coverage;
  assert.equal(none.status,"unavailable");
  assert.match(accountCoverageMessage(none),/no indexes for this reset/);
  const empty = accountRecord([index(reset,"empty",[[2,[]],[3,[]]])],reset,account);
  assert.equal(empty.observations.length,0);
  assert.equal(empty.coverage.status,"partial");
  assert.match(accountCoverageMessage(empty.coverage),/complete reset history are not established/);
});

test("transaction account index matches exact identities and preserves reset and source", () => {
  const muxed = "MAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB5IG";
  const second = "cd".repeat(32), third = "ef".repeat(32);
  const batch = (date,source,extra) => validateIndex({schema:"stellar-testnet-search-v1",
    reset_date:date,source_uri:source,artifact_sha256:digest,ledgers:[{sequence:2,
      transaction_hashes:[digest,second,third],account_addresses:[account],
      muxed_account_addresses:[muxed],...extra}]});
  const maps = {transaction_account_addresses:{[digest]:[account],[second]:[]},
    transaction_muxed_account_addresses:{[digest]:[muxed],[second]:[]}};
  const indexes = [batch(reset,"first",maps),batch(other,"elsewhere",maps),
    batch(reset,"overlap",maps),batch(reset,"legacy",{})];
  for (const address of [account,muxed]) {
    const result = accountTransactions(indexes,reset,address);
    assert.deepEqual(result.observations.map(row => [row.reset,row.source,row.position,row.hash]),
      [[reset,"first",0,digest],[reset,"overlap",0,digest]]);
    assert.equal(result.missingTransactionMetadata,5);
  }
  for (const bad of [null,[],{[digest]:[account,account]},{[digest]:[muxed]},
    {[digest.toUpperCase()]:[account]},{["12".repeat(32)]:[account]}]) {
    assert.throws(() => batch(reset,"bad",{transaction_account_addresses:bad}),/Invalid transaction account/);
  }
  assert.throws(() => batch(reset,"bad",{transaction_hashes:[digest,digest],
    transaction_account_addresses:{[digest]:[account]}}),/Invalid transaction account/);
  assert.throws(() => batch(reset,"bad",{account_addresses:[],
    transaction_account_addresses:{[digest]:[account]}}),/Invalid transaction account/);
});
