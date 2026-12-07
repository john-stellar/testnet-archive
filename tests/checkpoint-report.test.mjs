import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {checkpointDetails, readCheckpointReport} from "../web/checkpoint-report.mjs";

const report = {
  reset_date: "2025-12-18", network_id: "cee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472",
  first_ledger: 2, checkpoint_ledger: 63, checkpoint_hash: "a".repeat(64),
  verified_header_count: 62, scope: "Ledger headers linked to supplied checkpoint"
};
const ingestion = checkpoint => ({independent_verification: {checkpoint}});

test("checkpoint report displays only the reset-qualified anchored interval", () => {
  const details = checkpointDetails(report);
  assert.match(details.status, /Reported checkpoint match/);
  assert.deepEqual(Object.fromEntries(details.rows), {
    "Reset date": "2025-12-18", "Reported anchored interval": "2 – 63",
    "Checkpoint ledger": "63", "Checkpoint header SHA-256": "a".repeat(64),
    "Reported verified headers": "62"
  });
  assert.match(details.limitation, /does not repeat checkpoint verification/);
  assert.match(details.limitation, /SCP signatures are not verified/);
  assert.deepEqual(checkpointDetails(ingestion({...report, status: "anchored-headers"})), details);
});

test("unavailable evidence is not a successful checkpoint match", () => {
  for (const reason of ["no checkpoint supplied", "checkpoint outside this reset or batch"]) {
    const details = checkpointDetails(ingestion({status: "unavailable", reason}));
    assert.match(details.status, /^Unavailable/);
    assert.deepEqual(details.rows, []);
  }
});

test("invalid or contradictory evidence cannot be displayed as a match", () => {
  for (const invalid of [null, {}, {...report, network_id:"b".repeat(64)},
    {...report, reset_date:"2025-02-30"}, {...report, checkpoint_hash:"bad"},
    {...report, checkpoint_ledger:1}, {...report, verified_header_count:63},
    {...report, status:"failed"}, ingestion({...report, status:"failed"}),
    ingestion({status:"unavailable", reason:"unknown"})]) {
    assert.throws(() => checkpointDetails(invalid));
  }
});

test("local reader rejects oversized and duplicate-key reports", async () => {
  assert.equal((await readCheckpointReport(new Blob([JSON.stringify(report)]))).status,
    "Reported checkpoint match — headers only");
  await assert.rejects(readCheckpointReport(new Blob([" ".repeat(256 * 1024 + 1)])), /256 KiB/);
  await assert.rejects(readCheckpointReport(new Blob(['{"reset_date":"a","reset_date":"b"}'])), /Duplicate JSON key/);
});

test("local tools expose the checkpoint report form without network access", () => {
  const html = readFileSync(new URL("../web/local.html", import.meta.url), "utf8");
  assert.match(html, /connect-src 'none'/);
  assert.match(html, /id="checkpoint-file"/);
  assert.match(html, /id="checkpoint-status"[^>]+role="status"/);
  const app = readFileSync(new URL("../web/app.mjs", import.meta.url), "utf8");
  assert.match(app, /readCheckpointReport\(el\("checkpoint-file"\)/);
});
