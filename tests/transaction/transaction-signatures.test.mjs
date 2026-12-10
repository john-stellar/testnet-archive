import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {relatedRecord} from "../../web/record/record-navigation.mjs";
import {transactionSignatureDetails} from "../../web/transaction/transaction-signatures.mjs";

const hash = "ab".repeat(32), other = "cd".repeat(32), reset = "2025-06-18";
const signature = {hint:"00112233", signature:"ab".repeat(64)};
function index(source, fields = {}, date = reset) {
  return {schema:"stellar-testnet-search-v1", reset_date:date, artifact_sha256:hash,
    source_uri:source, ledgers:[{sequence:2, transaction_hashes:[hash, other], ...fields}]};
}

test("separate signature vectors preserve order, collisions, and opaque bytes", () => {
  const details = {envelope:[signature, {hint:signature.hint, signature:""}],
    inner:[{hint:"AABBCCDD", signature:"FF"}]};
  const rows = Object.fromEntries(transactionSignatureDetails(details));
  assert.equal(rows["Outer fee-bump envelope signatures"], "2");
  assert.equal(rows["Outer fee-bump envelope signature 1 bytes (hex)"], signature.signature);
  assert.equal(rows["Outer fee-bump envelope signature 2 hint (hex)"], signature.hint);
  assert.equal(rows["Outer fee-bump envelope signature 2 bytes (hex)"], "Empty (0 bytes)");
  assert.equal(rows["Inner transaction envelope signature 1 hint (hex)"], "aabbccdd");
  assert.equal(rows["Inner transaction envelope signature 1 bytes (hex)"], "ff");
  assert.match(rows["Signature interpretation"], /may collide.*Signer identity.*not established/);
  assert.equal(Object.fromEntries(transactionSignatureDetails({envelope:[]}))["Transaction envelope signatures"], "None recorded");
  assert.match(Object.fromEntries(transactionSignatureDetails(null))["Envelope signatures"], /Unavailable/);
});

test("signature observations are reset and hash qualified, including legacy omissions", () => {
  const current = index("current", {transaction_signatures:{[hash]:{envelope:[signature]}}});
  const legacy = index("legacy");
  const elsewhere = index("elsewhere", {transaction_signatures:{[hash]:{envelope:[]}}}, "2025-12-18");
  const selected = [current, legacy, elsewhere].map(validateIndex);
  assert.deepEqual(relatedRecord(selected, reset, 2, hash.toUpperCase()).observations.map(o => o.transactionSignatures),
    [{envelope:[signature]}, null]);
  assert.ok(relatedRecord(selected, reset, 2, other).observations.every(o => o.transactionSignatures === null));
});

test("reject malformed signature vectors, duplicate and foreign hashes, and oversized payloads", () => {
  const invalid = [null, [], {[hash]:null}, {[hash]:{}}, {[hash]:{envelope:null}},
    {[hash]:{envelope:Array(21).fill(signature)}}, {[hash]:{envelope:[{hint:"00",signature:""}]}},
    {[hash]:{envelope:[{hint:"00112233",signature:"a"}]}},
    {[hash]:{envelope:[{hint:"00112233",signature:"aa".repeat(65)}]}},
    {[hash]:{envelope:[{hint:"00112233",signature:"aa\n"}]}},
    {[hash]:{envelope:[],inner:null}}, {["ef".repeat(32)]:{envelope:[]}}];
  for (const value of invalid) assert.throws(() => validateIndex(index("bad", {transaction_signatures:value})),
    /Invalid transaction signatures/);
  assert.throws(() => validateIndex(index("duplicate", {transaction_hashes:[hash, hash.toUpperCase()],
    transaction_signatures:{[hash]:{envelope:[]}}})), /Invalid transaction signatures/);
});
