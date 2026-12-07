// XDR OperationType discriminants 0–23 are classic operation types.
// Preserve their canonical SDK names even for historical submissions.
// Reference: https://developers.stellar.org/docs/learn/fundamentals/transactions/list-of-operations
const classic = [
  ["CREATE_ACCOUNT", 0], ["PAYMENT", 0], ["PATH_PAYMENT_STRICT_RECEIVE", 0],
  ["MANAGE_SELL_OFFER", 0], ["CREATE_PASSIVE_SELL_OFFER", 0], ["SET_OPTIONS", 0],
  ["CHANGE_TRUST", 0], ["ALLOW_TRUST", 0], ["ACCOUNT_MERGE", 0],
  ["INFLATION", 0, 12], ["MANAGE_DATA", 2], ["BUMP_SEQUENCE", 10],
  ["MANAGE_BUY_OFFER", 11], ["PATH_PAYMENT_STRICT_SEND", 12],
  ["CREATE_CLAIMABLE_BALANCE", 14], ["CLAIM_CLAIMABLE_BALANCE", 14],
  ["BEGIN_SPONSORING_FUTURE_RESERVES", 14], ["END_SPONSORING_FUTURE_RESERVES", 14],
  ["REVOKE_SPONSORSHIP", 14], ["CLAWBACK", 17], ["CLAWBACK_CLAIMABLE_BALANCE", 17],
  ["SET_TRUST_LINE_FLAGS", 17], ["LIQUIDITY_POOL_DEPOSIT", 18], ["LIQUIDITY_POOL_WITHDRAW", 18]
];
const classicTypes = new Map(classic.map(([name, introduced, retired = null], code) =>
  [name, {code, introduced, retired}]));
const sorobanTypes = new Map([
  ["INVOKE_HOST_FUNCTION", 24], ["EXTEND_FOOTPRINT_TTL", 25], ["RESTORE_FOOTPRINT", 26]
]);

// This is type-level history, not a validity or execution check. In particular,
// a closing header may include a protocol upgrade applied after the transaction.
export function decodeOperationType(type, protocolVersion = null) {
  if (protocolVersion !== null && (!Number.isInteger(protocolVersion) ||
      protocolVersion < 0 || protocolVersion > 0xffffffff)) {
    throw new Error("Invalid recorded protocol version.");
  }
  const entry = classicTypes.get(type);
  if (!entry) return sorobanTypes.has(type)
    ? {family: "soroban", code: sorobanTypes.get(type), availability: "not-classic"}
    : {family: "unknown", code: null, availability: "unknown-type"};
  const availability = protocolVersion === null ? "unknown-protocol" :
    protocolVersion < entry.introduced ? "before-introduction" :
    entry.retired !== null && protocolVersion >= entry.retired ? "retired" : "recognized";
  return {family: "classic", ...entry, availability};
}

export function operationTypeContext(type, protocolVersion = null) {
  const decoded = decodeOperationType(type, protocolVersion);
  const protocol = protocolVersion === null ? "header protocol unavailable" : "header protocol " + protocolVersion;
  if (decoded.family === "unknown") return "Unknown type · " + protocol;
  if (decoded.family === "soroban") return "Soroban #" + decoded.code + " · " + protocol;
  const history = decoded.availability === "before-introduction" ? " · introduced at " + decoded.introduced :
    decoded.availability === "retired" ? " · retired at " + decoded.retired :
    decoded.availability === "recognized" ? " · recognized" : "";
  return "Classic #" + decoded.code + " · " + protocol + history;
}
