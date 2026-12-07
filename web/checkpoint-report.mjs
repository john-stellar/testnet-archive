import {strictManifest, validDate, validateBounds, MAX_MANIFEST} from "./manifest.mjs";

const NETWORK_ID = "cee0302d59844d32bdca915c8203dd44b33fbb7edc19051ea37abedf28ecd472";
const LIMITATION = "Report only — the browser does not repeat checkpoint verification or authenticate the supplied hash. Transaction contents, execution metadata, and SCP signatures are not verified.";

export function checkpointDetails(report) {
  const invalid = () => { throw new Error("Invalid checkpoint verification report."); };
  if (!report || typeof report !== "object" || Array.isArray(report)) invalid();
  const ingestion = Object.hasOwn(report, "independent_verification");
  const evidence = ingestion ? report.independent_verification?.checkpoint : report;
  if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) invalid();
  if (ingestion && evidence.status === "unavailable") {
    if (!["no checkpoint supplied", "checkpoint outside this reset or batch"].includes(evidence.reason)) invalid();
    return {status: "Unavailable — " + evidence.reason, rows: [], limitation: LIMITATION};
  }
  if ((ingestion && evidence.status !== "anchored-headers") ||
      (!ingestion && Object.hasOwn(evidence, "status")) ||
      !validDate(evidence.reset_date) || evidence.network_id !== NETWORK_ID ||
      typeof evidence.checkpoint_hash !== "string" ||
      !/^[a-f0-9]{64}$/.test(evidence.checkpoint_hash)) invalid();
  validateBounds(evidence.first_ledger, evidence.checkpoint_ledger);
  if (evidence.verified_header_count !== evidence.checkpoint_ledger - evidence.first_ledger + 1) invalid();
  return {
    status: "Reported checkpoint match — headers only",
    rows: [
      ["Reset date", evidence.reset_date],
      ["Reported anchored interval", evidence.first_ledger + " – " + evidence.checkpoint_ledger],
      ["Checkpoint ledger", String(evidence.checkpoint_ledger)],
      ["Checkpoint header SHA-256", evidence.checkpoint_hash],
      ["Reported verified headers", String(evidence.verified_header_count)]
    ],
    limitation: LIMITATION
  };
}

export async function readCheckpointReport(file) {
  if (!file || file.size > MAX_MANIFEST) throw new Error("Select a checkpoint report of at most 256 KiB.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Report changed while reading.");
  return checkpointDetails(strictManifest(new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(bytes)));
}
