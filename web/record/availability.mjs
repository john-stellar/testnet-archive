import {validDate} from "../manifest.mjs";

// The published snapshot tracks imported ledger ranges, not individual records.
// Absence is established only when a matching ledger was actually examined.
export function lookupAvailability(coverage, reset, sequence, {found = false, assessed = false} = {}) {
  if (!validDate(reset) || !Number.isInteger(sequence) || sequence < 2 ||
      sequence > 4294967295) throw new Error("Invalid reset-qualified lookup.");
  if (found) return "found";
  const known = coverage && (coverage.state === "ready" || coverage.state === "empty");
  const covered = known && coverage.value?.some(row => row.reset_date === reset &&
    row.covered_ranges.some(range => sequence >= range.first && sequence <= range.last));
  // A local matching index can be newer than the hosted coverage snapshot.
  // Restrict this proof to selected indexes; never infer archive-wide absence.
  if (assessed) return covered ? "absent" : "absent-selected";
  if (!known) return "unknown";
  return covered ? "unresolved" : "not-imported";
}

export function indexedLedgerPresent(indexes, reset, sequence) {
  return indexes.some(index => index.reset_date === reset &&
    index.ledgers.some(ledger => ledger.sequence === sequence));
}

export function lookupAvailabilityMessage(state, type) {
  switch (state) {
    case "not-imported":
      return type + " is not yet included in the published imported coverage for this reset and ledger.";
    case "absent":
      return type + " is absent from the selected indexed ledger within published imported coverage. This does not establish absence from other imported observations.";
    case "absent-selected":
      return type + " is absent from the selected indexed ledger. Published import coverage is missing or does not include this ledger; archive-wide absence is unknown.";
    case "unresolved":
      return "This ledger is within published imported coverage, but its " + type.toLowerCase() +
        " has not been resolved from the selected indexes. Load the matching indexes.";
    case "unknown":
      return "Published import coverage is unavailable. This " + type.toLowerCase() +
        " cannot be classified as not yet imported or absent from the archive.";
    default:
      return type + " was found in the selected indexes.";
  }
}
