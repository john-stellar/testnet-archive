// Export the same reset-qualified observations shown by the explorer, not a
// reconstructed envelope or proof of application. Keep the v1 schema explicit.
export function transactionRecordExport(record) {
  if (record.hash === null || !record.observations.length) {
    throw new Error("A matching transaction record is required.");
  }
  return {
    schema: "stellar-testnet-transaction-record-v1",
    network: "Testnet",
    reset_date: record.reset,
    ledger_sequence: record.sequence,
    transaction_hash: record.hash,
    verification: "not_checked",
    scope: "Selected local search indexes only; not independently verified or complete XDR. Null means unavailable. Operations are submitted, not necessarily applied. State changes may be previews; signatures do not establish signer identity or validity.",
    observations: record.observations.map(observation => {
      const positions = [];
      for (const [position, hash] of observation.hashes.entries()) {
        if (hash === record.hash) positions.push(position);
      }
      const unique = positions.length === 1;
      return {
        source_uri: observation.source,
        artifact_sha256: observation.digest,
        transaction_positions: positions,
        ledger_transaction_count: observation.hashes.length,
        envelope: unique ? observation.transactionEnvelope ?? null : null,
        fee_bid_stroops: unique ? observation.feeBid ?? null : null,
        fee_charged_stroops: unique ? observation.feeCharged ?? null : null,
        result: unique ? observation.transactionResult ?? null : null,
        memo_preconditions: unique ? observation.transactionConditions ?? null : null,
        operations: unique ? observation.transactionOperations ?? null : null,
        state_changes: unique ? observation.transactionChanges ?? null : null,
        signatures: unique ? observation.transactionSignatures ?? null : null
      };
    })
  };
}

export function downloadTransactionRecord(doc, record) {
  const data = transactionRecordExport(record);
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2) + "\n"], {type:"application/json"}));
  const link = doc.createElement("a");
  link.href = url;
  link.download = "transaction-" + data.reset_date + "-" + data.ledger_sequence + "-" + data.transaction_hash + ".json";
  try {
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
