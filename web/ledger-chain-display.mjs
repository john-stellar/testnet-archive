const MAX_LEDGER = 4294967295;
const HASH = /^[0-9a-f]{64}$/i;

function normalizedHash(value) {
  return typeof value === "string" && HASH.test(value) && value.length === 64
    ? value.toLowerCase() : null;
}

// Compare only immediate neighbors in the same reset, including across batches.
// Retain missing and conflicting observations rather than choosing a source.
function compareLink(indexes, reset, neighborSequence, currentHash, neighborField) {
  if (neighborSequence < 2 || neighborSequence > MAX_LEDGER) {
    return "Not applicable — outside the supported ledger sequence range";
  }
  const hashes = [];
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    const ledger = index.ledgers[neighborSequence - index.ledgers[0]?.sequence];
    if (ledger?.sequence === neighborSequence) hashes.push(normalizedHash(ledger[neighborField]));
  }
  if (!hashes.length) return "Not checked — adjacent ledger missing from selected indexes";
  const expected = normalizedHash(currentHash);
  const known = hashes.filter(hash => hash !== null);
  if (!expected || !known.length) return "Not checked — required recorded hashes unavailable";
  const matches = known.filter(hash => hash === expected).length;
  if (new Set(known).size > 1) {
    return `Conflicting adjacent hashes — ${matches} of ${known.length} recorded hashes match; ${hashes.length - known.length} unavailable`;
  }
  if (!matches) return `Mismatch — ${known.length} recorded adjacent hash(es) disagree; ${hashes.length - known.length} unavailable`;
  if (known.length !== hashes.length) {
    return `Partial match — ${matches} recorded adjacent hash(es) match; ${hashes.length - known.length} unavailable`;
  }
  return `Match — ${matches} recorded adjacent hash(es) agree`;
}

export function ledgerChainDetails(indexes, reset, sequence, observation) {
  return [
    ["Previous-ledger chain link", compareLink(indexes, reset, sequence - 1,
      observation.previousLedgerHash, "ledger_hash")],
    ["Next-ledger chain link", compareLink(indexes, reset, sequence + 1,
      observation.ledgerHash, "previous_ledger_hash")],
    ["Chain verification basis", "Recorded hash comparison only — header XDR, archive bytes, and consensus are not independently verified"]
  ];
}
