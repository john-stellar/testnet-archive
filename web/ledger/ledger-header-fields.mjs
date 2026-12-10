// Optional fields from the recorded LedgerHeader, not an authenticity proof.
const hash = value => typeof value === "string" && /^[0-9a-f]{64}$/i.test(value) && value.length === 64;
const uint32 = value => Number.isInteger(value) && value >= 0 && value <= 4294967295;
function integer(value, min, max) {
  return typeof value === "string" && value.length <= 20 &&
    /^(?:0|-?[1-9][0-9]*)$/.test(value) && !/\s/.test(value) &&
    BigInt(value) >= min && BigInt(value) <= max;
}
const int64 = value => integer(value, -(2n ** 63n), 2n ** 63n - 1n);
const uint64 = value => integer(value, 0n, 2n ** 64n - 1n);

const fields = [
  ["Bucket-list hash", "bucket_list_hash", hash],
  ["Skip-list hashes", "skip_list", value => Array.isArray(value) && value.length === 4 && value.every(hash)],
  ["Total coins (stroops)", "total_coins", int64],
  ["Fee pool (stroops)", "fee_pool", int64],
  ["Inflation sequence", "inflation_seq", uint32],
  ["ID pool", "id_pool", uint64],
  ["Base fee (stroops)", "base_fee", uint32],
  ["Base reserve (stroops)", "base_reserve", uint32],
  ["Maximum transaction-set size", "max_tx_set_size", uint32]
];

export function validateHeaderFields(ledger) {
  if (!Object.hasOwn(ledger, "header_fields")) return;
  const values = ledger.header_fields;
  if (!values || typeof values !== "object" || Array.isArray(values) ||
      !fields.every(([, key, valid]) => Object.hasOwn(values, key) && valid(values[key]))) {
    throw new Error("Invalid additional ledger header fields in search index.");
  }
}

export function headerFieldRows(values) {
  if (!values) return [["Additional ledger header fields", "Not recorded in this index — regenerate the index"]];
  return fields.flatMap(([label, key]) => key === "skip_list"
    ? values[key].map((value, i) => ["Skip-list hash " + (i + 1), value.toLowerCase()])
    : [[label, key === "bucket_list_hash" ? values[key].toLowerCase() : String(values[key])]]);
}
