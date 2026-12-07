// Keep the symbolic and numeric XDR discriminants. Derive status from the
// outer result rather than a separately supplied, potentially inconsistent flag.
const unavailable = "Unavailable in this index — regenerate from XDR";
const invalid = () => { throw new Error("Invalid transaction result in search index."); };
const names = new Map([
  [0, "txSUCCESS"], [1, "txFEE_BUMP_INNER_SUCCESS"], [-1, "txFAILED"],
  [-2, "txTOO_EARLY"], [-3, "txTOO_LATE"], [-4, "txMISSING_OPERATION"],
  [-5, "txBAD_SEQ"], [-6, "txBAD_AUTH"], [-7, "txINSUFFICIENT_BALANCE"],
  [-8, "txNO_ACCOUNT"], [-9, "txINSUFFICIENT_FEE"], [-10, "txBAD_AUTH_EXTRA"],
  [-11, "txINTERNAL_ERROR"], [-12, "txNOT_SUPPORTED"], [-13, "txFEE_BUMP_INNER_FAILED"],
  [-14, "txBAD_SPONSORSHIP"], [-15, "txBAD_MIN_SEQ_AGE_OR_GAP"],
  [-16, "txMALFORMED"], [-17, "txSOROBAN_INVALID"]
]);
const knownNames = new Set(names.values());
function validateCode(result) {
  if (!result || typeof result !== "object" || Array.isArray(result) ||
      !Number.isInteger(result.code) || result.code < -2147483648 || result.code > 2147483647 ||
      typeof result.name !== "string" || !/^tx[A-Z][A-Z0-9_]{0,62}$/.test(result.name) ||
      (names.has(result.code) ? names.get(result.code) !== result.name : knownNames.has(result.name))) invalid();
}

export function validateTransactionResults(ledger) {
  if (!Object.hasOwn(ledger, "transaction_results")) return;
  const results = ledger.transaction_results;
  if (!results || typeof results !== "object" || Array.isArray(results)) invalid();
  const hashes = new Set(ledger.transaction_hashes.map(hash => hash.toLowerCase()));
  for (const [hash, result] of Object.entries(results)) {
    if (!hashes.has(hash)) invalid();
    validateCode(result);
    const feeBump = result.code === 1 || result.code === -13;
    if (feeBump !== Object.hasOwn(result, "inner")) invalid();
    if (feeBump) {
      validateCode(result.inner);
      if (Object.hasOwn(result.inner, "inner") || result.inner.code === 1 || result.inner.code === -13) invalid();
    }
  }
}

export function transactionResultDetails(result) {
  if (result == null) return [["Transaction status", unavailable], ["Transaction result code", unavailable]];
  const status = result.code === 0 || result.code === 1 ? "Success" :
    result.code < 0 ? "Failure" : "Unknown result code";
  const format = value => value.name + " (" + value.code + ")";
  return [["Transaction status", status], ["Transaction result code", format(result)],
    ...(result.inner ? [["Fee-bump inner result code", format(result.inner)]] : [])];
}
