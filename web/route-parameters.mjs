import {validDate} from "./manifest.mjs";
import {parseQuery} from "./search.mjs";

const MAX_UINT32 = 4294967295;
const DECIMAL = /^(?:0|[1-9][0-9]*)$/;
const HASH = /^[0-9a-f]{64}$/i;

// Normalize identifiers before generating URLs. Never coerce decimals from
// floating-point values, exponent notation, or signed strings.
export function routeReset(value) {
  if (!validDate(value)) throw new Error("Invalid reset date.");
  return value;
}

export function routeInteger(value, minimum = 0, maximum = MAX_UINT32) {
  if (!Number.isInteger(minimum) || !Number.isInteger(maximum) || minimum > maximum) {
    throw new Error("Invalid route integer bounds.");
  }
  const number = typeof value === "number" ? value :
    typeof value === "string" && DECIMAL.test(value) ? Number(value) : NaN;
  if (!Number.isSafeInteger(number) || number < minimum || number > maximum ||
      (typeof value === "string" && String(number) !== value)) {
    throw new Error("Invalid route integer.");
  }
  return number;
}

export function routeHash(value) {
  if (typeof value !== "string" || !HASH.test(value)) {
    throw new Error("Invalid route hash.");
  }
  return value.toLowerCase();
}

export function routeAddress(value, type) {
  if (typeof value !== "string" || !["G", "M", "C"].includes(type) ||
      !value.startsWith(type)) throw new Error("Invalid Stellar route address.");
  try {
    if (parseQuery(value).address === value) return value;
  } catch {
    // Do not accept trimmed or checksum-invalid aliases.
  }
  throw new Error("Invalid Stellar route address.");
}

// The public fragment format is an ordered, unescaped compatibility contract.
// A strict match also rejects duplicate keys, unknown fields, and encoded
// delimiters that could otherwise change a record's historical identity.
export function routeFragment(fragment, fields) {
  if (typeof fragment !== "string" || !fragment.startsWith("#") ||
      fragment.length > 512 || !Array.isArray(fields) || !fields.length) {
    throw new Error("Invalid route fragment.");
  }
  const parts = fragment.slice(1).split("&");
  if (parts.length !== fields.length) throw new Error("Invalid route fragment.");
  const values = {};
  for (let i = 0; i < fields.length; i++) {
    const [name, optional = false] = Array.isArray(fields[i]) ? fields[i] : [fields[i], false];
    const part = parts[i];
    if (!part.startsWith(name + "=")) throw new Error("Invalid route fragment.");
    const value = part.slice(name.length + 1);
    if ((!optional && !value) || /[&=#%+\\\s]/.test(value)) {
      throw new Error("Invalid route fragment.");
    }
    values[name] = value;
  }
  return values;
}
