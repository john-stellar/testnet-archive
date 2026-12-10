// The close time is an unsigned XDR TimePoint in whole Unix seconds.
// Accept safe numeric timestamps from existing index producers as well as
// canonical decimal strings, which preserve the entire uint64 range.
export function validTransactionCloseTime(value) {
  return (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) ||
    (typeof value === "string" && /^(0|[1-9][0-9]{0,19})$/.test(value) &&
      BigInt(value) <= 18446744073709551615n);
}

export function transactionDetails(observation, hash) {
  const positions = [];
  for (const [position, candidate] of observation.hashes.entries()) {
    if (candidate === hash) positions.push(position);
  }
  const value = observation.transactionCloseTime;
  let timestamp = "Unavailable in this index — regenerate from XDR";
  if (validTransactionCloseTime(value)) {
    const seconds = BigInt(value);
    timestamp = seconds <= 253402300799n
      ? new Date(Number(seconds) * 1000).toISOString().replace(".000Z", "Z")
      : seconds.toString() + " Unix seconds (outside supported UTC calendar range)";
  }
  return [
    ["Ledger position (zero-based application order)", positions.join(", ")],
    ["Transaction timestamp (ledger close time, UTC)", timestamp]
  ];
}
