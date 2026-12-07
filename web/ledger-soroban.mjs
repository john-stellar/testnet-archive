// Preserve uint64 values as canonical decimal strings rather than JS numbers.
const MAX_UINT64 = 18446744073709551615n;

export function validateSorobanResources(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("Invalid Soroban resource information in search index.");
  }
  if (value.state === "unsupported" && Object.keys(value).length === 1) return;
  if (value.state === "available" && Object.keys(value).length === 3 &&
      typeof value.live_state_bytes === "string" &&
      /^(?:0|[1-9][0-9]{0,19})$/.test(value.live_state_bytes) &&
      BigInt(value.live_state_bytes) <= MAX_UINT64 &&
      Number.isInteger(value.evicted_key_count) &&
      value.evicted_key_count >= 0 && value.evicted_key_count <= 4294967295) return;
  throw new Error("Invalid Soroban resource information in search index.");
}

export function ledgerSorobanDetails(observation) {
  const resources = observation.sorobanResources;
  const missing = resources?.state === "unsupported"
    ? "Not exposed by this metadata version"
    : "Unavailable in this index — regenerate from XDR";
  return [
    ["Live Soroban state (bytes)", resources?.live_state_bytes ?? missing],
    ["Recorded Soroban eviction keys", resources?.evicted_key_count ?? missing]
  ];
}
