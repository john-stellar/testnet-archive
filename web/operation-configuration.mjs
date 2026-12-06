const fields = {
  clear_flags: "Clear flags", set_flags: "Set flags", master_weight: "Master weight",
  low_threshold: "Low threshold", med_threshold: "Medium threshold", high_threshold: "High threshold"
};
const supported = new Set(["SET_OPTIONS", "MANAGE_DATA", "BUMP_SEQUENCE"]);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const uint32 = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const hex = (value, max) => typeof value === "string" && value.length <= max * 2 &&
  /^(?:[0-9a-f]{2})*$/.test(value);
const int64 = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);

function signerKey(value) {
  if (!hex(value, 104) || value.length < 72) return false;
  const type = value.slice(0, 8);
  if (["00000000", "00000001", "00000002"].includes(type)) return value.length === 72;
  if (type !== "00000003" || value.length < 80) return false;
  const length = parseInt(value.slice(72, 80), 16);
  return length <= 64 && value.length === 80 + Math.ceil(length / 4) * 8 &&
    /^0*$/.test(value.slice(80 + length * 2));
}

export function validateOperationConfiguration(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_operation_configuration")) return;
  const map = ledger.transaction_operation_configuration;
  const fail = () => { throw new Error("Invalid operation configuration in search index."); };
  const account = (value, pattern) => typeof value === "string" && pattern.test(value) && validAddress(value);
  if (!object(map)) fail();
  for (const [hash, vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || types.length !== vector.length) fail();
    for (let i = 0; i < vector.length; i++) {
      const row = vector[i], type = types[i];
      if (row === null) continue;
      if (!supported.has(type) || !object(row) || !account(row.source, /^[GM]/)) fail();
      if (type === "SET_OPTIONS") {
        for (const [key, value] of Object.entries(row)) {
          if (key === "source") continue;
          if (Object.hasOwn(fields, key)) { if (!uint32(value)) fail(); }
          else if (key === "inflation_destination") { if (!account(value, /^G/)) fail(); }
          else if (key === "home_domain_hex") { if (!hex(value, 32)) fail(); }
          else if (key === "signer") {
            if (!object(value) || Object.keys(value).length !== 2 ||
                !signerKey(value.key_xdr) || !uint32(value.weight)) fail();
          } else fail();
        }
      } else if (type === "MANAGE_DATA") {
        if (Object.keys(row).length !== 3 || !hex(row.name_hex, 64) ||
            !(row.value_hex === null || hex(row.value_hex, 64))) fail();
      } else if (Object.keys(row).length !== 2 || !int64(row.bump_to)) fail();
    }
  }
}

function opaqueLabel(value) {
  if (value === "") return '"" (empty)';
  const bytes = Uint8Array.from(value.match(/../g), byte => parseInt(byte, 16));
  try {
    const decoded = new TextDecoder("utf-8", {fatal:true}).decode(bytes);
    if (/^[ -~]+$/.test(decoded)) return JSON.stringify(decoded);
  } catch { /* Keep non-UTF-8 bytes exact. */ }
  return "0x" + value;
}

export function configurationSummary(type, row) {
  if (!supported.has(type)) return "—";
  if (!row) return "Unavailable in this index — regenerate from XDR";
  const prefix = "Source: " + row.source + "; ";
  if (type === "BUMP_SEQUENCE") return prefix + "Bump to sequence: " + row.bump_to;
  if (type === "MANAGE_DATA") return prefix + "Data name: " + opaqueLabel(row.name_hex) +
    "; " + (row.value_hex === null ? "Delete data entry" : "Set data value: " + opaqueLabel(row.value_hex));
  const options = [];
  if (Object.hasOwn(row, "inflation_destination")) options.push("Inflation destination: " + row.inflation_destination);
  for (const [key, label] of Object.entries(fields)) {
    if (Object.hasOwn(row, key)) options.push(label + ": " + row[key]);
  }
  if (Object.hasOwn(row, "home_domain_hex")) options.push("Home domain: " + opaqueLabel(row.home_domain_hex));
  if (Object.hasOwn(row, "signer")) {
    const key = row.signer.key_xdr;
    const kind = ["Ed25519", "Preauthorized transaction", "Hash-X", "Ed25519 signed payload"][parseInt(key.slice(0, 8), 16)];
    options.push("Signer " + kind + " (XDR hex): " + key + "; Weight: " + row.signer.weight +
      (row.signer.weight === 0 ? " (remove signer)" : ""));
  }
  return prefix + (options.length ? options.join("; ") : "No option fields supplied");
}
