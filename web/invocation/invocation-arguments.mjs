import {quoteArchiveText} from "../archive/archive-text.mjs";

// Match the bounded exporter preview; retain exact signed/unsigned integers.
const maxArguments = 16, maxBytes = 512, maxDepth = 12;
const integers = new Map([
  ["SCV_U32",[32,false]], ["SCV_I32",[32,true]], ["SCV_U64",[64,false]],
  ["SCV_I64",[64,true]], ["SCV_TIMEPOINT",[64,false]], ["SCV_DURATION",[64,false]],
  ["SCV_U128",[128,false]], ["SCV_I128",[128,true]],
  ["SCV_U256",[256,false]], ["SCV_I256",[256,true]]
]);
const kinds = ["SCV_BOOL","SCV_VOID","SCV_ERROR","SCV_U32","SCV_I32","SCV_U64",
  "SCV_I64","SCV_TIMEPOINT","SCV_DURATION","SCV_U128","SCV_I128","SCV_U256","SCV_I256",
  "SCV_BYTES","SCV_STRING","SCV_SYMBOL","SCV_VEC","SCV_MAP","SCV_ADDRESS",
  "SCV_CONTRACT_INSTANCE","SCV_LEDGER_KEY_CONTRACT_INSTANCE","SCV_LEDGER_KEY_NONCE"];
const blobs = new Set(["SCV_BYTES","SCV_STRING","SCV_SYMBOL"]);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const fields = (row, keys) => Object.keys(row).length === keys.length &&
  keys.every(key => Object.hasOwn(row,key));
const hex = (value, max) => typeof value === "string" && value.length <= max * 2 &&
  value.length % 2 === 0 && /^[a-f0-9]*$/.test(value);
const integer = (value, [bits,signed]) => {
  if (typeof value !== "string" || value.length > 79 || !/^(?:0|-?[1-9][0-9]*)$/.test(value)) return false;
  const n = BigInt(value), limit = 1n << BigInt(bits - Number(signed));
  return n >= (signed ? -limit : 0n) && n < limit;
};

export function validInvocationArguments(args, count, validAddress) {
  if (!Array.isArray(args) || args.length !== Math.min(count,maxArguments)) return false;
  function valid(row, depth, budget) {
    if (--budget.nodes < 0 || depth > maxDepth || !object(row) ||
        typeof row.type !== "string" || !/^SCV_[A-Z0-9_]{1,64}$/.test(row.type)) return false;
    const type = row.type;
    if (fields(row,["type","xdr_bytes","sha256"])) return depth === 0 &&
      Number.isSafeInteger(row.xdr_bytes) && row.xdr_bytes > maxBytes &&
      row.xdr_bytes % 4 === 0 && typeof row.sha256 === "string" && /^[a-f0-9]{64}$/.test(row.sha256);
    if (fields(row,["type","xdr_hex"])) {
      if (!hex(row.xdr_hex,maxBytes) || row.xdr_hex.length < 8 || row.xdr_hex.length % 8) return false;
      const tag = parseInt(row.xdr_hex.slice(0,8),16);
      return kinds[tag] === type || (tag >= kinds.length && !kinds.includes(type));
    }
    if (blobs.has(type)) return fields(row,["type","hex"]) && hex(row.hex,type === "SCV_SYMBOL" ? 32 : maxBytes - 8);
    if (!fields(row,["type","value"])) return false;
    const value = row.value;
    if (integers.has(type)) return integer(value,integers.get(type));
    if (type === "SCV_BOOL") return typeof value === "boolean";
    if (type === "SCV_VOID") return value === null;
    if (type === "SCV_ADDRESS") return typeof value === "string" && /^[GC]/.test(value) && validAddress(value);
    if (type === "SCV_VEC" || type === "SCV_MAP") {
      if (depth >= maxDepth) return false;
      if (value === null) return true;
      if (!Array.isArray(value) || value.length > 128) return false;
      return type === "SCV_VEC" ? value.every(item => valid(item,depth+1,budget)) :
        value.every(item => object(item) && fields(item,["key","value"]) &&
          valid(item.key,depth+1,budget) && valid(item.value,depth+1,budget));
    }
    return false;
  }
  return args.every(row => valid(row,0,{nodes:128}));
}

export function formatInvocationArgument(row) {
  const label = row.type;
  if (Object.hasOwn(row,"sha256")) return label + " (oversized XDR: " + row.xdr_bytes +
    " bytes; SHA-256: " + row.sha256 + ")";
  if (Object.hasOwn(row,"xdr_hex")) return label + " XDR 0x" + row.xdr_hex;
  if (Object.hasOwn(row,"hex")) {
    if (label !== "SCV_BYTES") {
      try {
        const bytes = Uint8Array.from(row.hex.match(/../g) ?? [],byte => parseInt(byte,16));
        return label + " " + quoteArchiveText(new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(bytes));
      } catch { /* Invalid UTF-8 stays byte-exact. */ }
    }
    return label + " 0x" + row.hex;
  }
  if (row.value === null) return label + " null";
  if (label === "SCV_VEC") return label + " [" + row.value.map(formatInvocationArgument).join(", ") + "]";
  if (label === "SCV_MAP") return label + " {" + row.value.map(entry =>
    formatInvocationArgument(entry.key) + ": " + formatInvocationArgument(entry.value)).join(", ") + "}";
  return label + " " + row.value;
}

export function invocationArgumentSummary(count, args) {
  if (count === 0) return "No arguments";
  if (!args) return count + " argument(s); values unavailable — regenerate from XDR";
  const rows = args.map((row, i) => "Argument " + i + ": " + formatInvocationArgument(row));
  if (args.length < count) rows.push("Showing " + args.length + " of " + count +
    " arguments; consult source XDR for the remainder.");
  return rows.join("; ");
}
