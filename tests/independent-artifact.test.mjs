import test from "node:test";
import assert from "node:assert/strict";
import {createHash, webcrypto} from "node:crypto";
import {checkIndependentArtifact} from "../web/independent-artifact.mjs";
import {MAX_ARTIFACT, sha256} from "../web/manifest.mjs";

const file = new Blob(["compressed fixture bytes"]);
const digest = createHash("sha256").update("compressed fixture bytes").digest("hex");
const other = "ab".repeat(32);
const hash = bytes => sha256(bytes, webcrypto.subtle);

test("independent verification hashes bytes and compares both claims", async () => {
  assert.deepEqual(await checkIndependentArtifact(file, digest.toUpperCase(), digest, hash),
    {actual:digest, pinMatches:true, indexMatches:true});
  assert.deepEqual(await checkIndependentArtifact(file, other, digest, hash),
    {actual:digest, pinMatches:false, indexMatches:true});
  assert.deepEqual(await checkIndependentArtifact(file, digest, other, hash),
    {actual:digest, pinMatches:true, indexMatches:false});
  assert.deepEqual(await checkIndependentArtifact(file, other, other, hash),
    {actual:digest, pinMatches:false, indexMatches:false});
});

test("missing, malformed, empty, oversized, and unstable inputs cannot pass", async () => {
  for (const pin of ["", null, "g".repeat(64), digest.slice(1)]) {
    await assert.rejects(checkIndependentArtifact(file, pin, digest, hash), /independently obtained/);
  }
  await assert.rejects(checkIndependentArtifact(file, digest, "invalid", hash), /recorded artifact/);
  for (const candidate of [null, new Blob([]), {size:MAX_ARTIFACT+1}]) {
    await assert.rejects(checkIndependentArtifact(candidate, digest, digest, hash), /nonempty original/);
  }
  await assert.rejects(checkIndependentArtifact({size:2, arrayBuffer:async () => new ArrayBuffer(1)}, digest, digest, hash), /changed while reading/);
});
