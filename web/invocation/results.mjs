import {quoteArchiveText} from "../archive/text.mjs";

// Decode the exact bounded SCVal XDR without floating-point integer conversion.
const maxBytes = 512;
const names = ["SCV_BOOL","SCV_VOID","SCV_ERROR","SCV_U32","SCV_I32","SCV_U64",
  "SCV_I64","SCV_TIMEPOINT","SCV_DURATION","SCV_U128","SCV_I128","SCV_U256","SCV_I256",
  "SCV_BYTES","SCV_STRING","SCV_SYMBOL","SCV_VEC","SCV_MAP","SCV_ADDRESS",
  "SCV_CONTRACT_INSTANCE","SCV_LEDGER_KEY_CONTRACT_INSTANCE","SCV_LEDGER_KEY_NONCE"];
const integerTypes = new Map([[3,[4,false]],[4,[4,true]],[5,[8,false]],[6,[8,true]],
  [7,[8,false]],[8,[8,false]],[9,[16,false]],[10,[16,true]],[11,[32,false]],[12,[32,true]]]);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const hex = bytes => Array.from(bytes,b => b.toString(16).padStart(2,"0")).join("");
const invalid = () => { throw new Error("Invalid invocation result in search index."); };
class UnsupportedValue extends Error {}

function strKey(version, payload) {
  const bytes = [version, ...payload];
  let crc = 0;
  for (const byte of bytes) {
    crc ^= byte << 8;
    for (let i = 0; i < 8; i++) crc = ((crc << 1) ^ (crc & 0x8000 ? 0x1021 : 0)) & 0xffff;
  }
  bytes.push(crc & 255, crc >> 8);
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = 0, buffer = 0, output = "";
  for (const byte of bytes) {
    buffer = (buffer << 8) | byte;
    bits += 8;
    while (bits >= 5) {
      bits -= 5;
      output += alphabet[(buffer >> bits) & 31];
    }
  }
  if (bits) output += alphabet[(buffer << (5 - bits)) & 31];
  return output;
}

export function decodeInvocationResult(raw, limit = maxBytes) {
  if (typeof raw !== "string" || raw.length < 8 || raw.length > limit * 2 ||
      raw.length % 8 !== 0 || !/^[a-f0-9]+$/.test(raw)) invalid();
  const bytes = Uint8Array.from(raw.match(/../g), b => parseInt(b,16));
  const view = new DataView(bytes.buffer);
  let offset = 0;
  function take(length) {
    if (length > bytes.length - offset) invalid();
    const result = bytes.subarray(offset,offset + length);
    offset += length;
    return result;
  }
  function uint() {
    if (offset + 4 > bytes.length) invalid();
    const result = view.getUint32(offset);
    offset += 4;
    return result;
  }
  function flag() {
    const n = uint();
    if (n > 1) invalid();
    return n === 1;
  }
  function integer(width,signed) {
    const data = take(width);
    let n = 0n;
    for (const byte of data) n = (n << 8n) | BigInt(byte);
    if (signed && (data[0] & 128)) n -= 1n << BigInt(width * 8);
    return n.toString();
  }
  function value(depth) {
    if (depth > 12) throw new UnsupportedValue();
    const kind = uint(), name = names[kind];
    if (integerTypes.has(kind)) return name + " " + integer(...integerTypes.get(kind));
    if (kind === 0) return name + " " + flag();
    if (kind === 1 || kind === 20) return name;
    if (kind === 2) return name + " (type " + uint() + ", code " + uint() + ")";
    if (kind === 13 || kind === 14 || kind === 15) {
      const length = uint();
      if (kind === 15 && length > 32) invalid();
      const data = take(length);
      if (take((4 - length % 4) % 4).some(byte => byte !== 0)) invalid();
      if (kind !== 13) {
        try {
          return name + " " + quoteArchiveText(new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(data));
        } catch { /* Retain byte-exact strings that are not UTF-8. */ }
      }
      return name + " 0x" + hex(data);
    }
    if (kind === 16 || kind === 17) {
      if (!flag()) return name + " null";
      const count = uint();
      if (count > (bytes.length - offset) / (kind === 16 ? 4 : 8)) invalid();
      const parts = [];
      for (let i = 0; i < count; i++) {
        const key = value(depth + 1);
        parts.push(kind === 16 ? key : key + ": " + value(depth + 1));
      }
      return name + (kind === 16 ? " [" : " {") + parts.join(", ") + (kind === 16 ? "]" : "}");
    }
    if (kind === 18) {
      const tag = uint();
      if (tag === 1) return name + " " + strKey(16,take(32));
      if (tag === 0 && uint() === 0) return name + " " + strKey(48,take(32));
      throw new UnsupportedValue();
    }
    if (kind === 19 && limit > maxBytes) {
      const executable = uint();
      if (executable > 1) throw new UnsupportedValue();
      const code = executable === 0 ? "Wasm " + hex(take(32)) : "Stellar Asset Contract";
      if (!flag()) return name + " " + code;
      const count = uint();
      if (count > (bytes.length - offset) / 8) invalid();
      const entries = [];
      for (let i = 0; i < count; i++) entries.push(value(depth + 1) + ": " + value(depth + 1));
      return name + " " + code + " {" + entries.join(", ") + "}";
    }
    if (kind === 21) return name + " " + integer(8,true);
    // Future or complex arms are retained verbatim; never guess their layout.
    throw new UnsupportedValue();
  }
  try {
    const result = value(0);
    if (offset !== bytes.length) invalid();
    return result;
  } catch (error) {
    if (!(error instanceof UnsupportedValue)) throw error;
    return (names[view.getUint32(0)] ?? "Unknown SCVal") + " (raw XDR; unsupported or depth-limited) 0x" + raw;
  }
}

function resultText(row) {
  if (!object(row)) invalid();
  if (Object.keys(row).length === 1 && Object.hasOwn(row,"xdr_hex")) {
    return decodeInvocationResult(row.xdr_hex);
  }
  if (Object.keys(row).length !== 3 || typeof row.type !== "string" ||
      !/^SCV_[A-Z0-9_]{1,64}$/.test(row.type) ||
      !Number.isSafeInteger(row.xdr_bytes) || row.xdr_bytes <= maxBytes || row.xdr_bytes % 4 ||
      typeof row.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(row.sha256)) invalid();
  return row.type + " (oversized return XDR: " + row.xdr_bytes + " bytes; SHA-256: " + row.sha256 + ")";
}

export function validateInvocationResults(ledger) {
  if (!Object.hasOwn(ledger,"transaction_invocation_results")) return;
  const map = ledger.transaction_invocation_results;
  if (!object(map)) invalid();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key,(counts.get(key) ?? 0) + 1);
  }
  for (const [hash,row] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    const host = ledger.transaction_operation_host_functions?.[hash]?.[0];
    const operation = ledger.transaction_operation_results?.[hash]?.[0];
    const tx = ledger.transaction_results?.[hash];
    if (counts.get(hash) !== 1 || types?.length !== 1 || types[0] !== "INVOKE_HOST_FUNCTION" ||
        host?.kind !== "HOST_FUNCTION_TYPE_INVOKE_CONTRACT" ||
        host.target_type !== "SC_ADDRESS_TYPE_CONTRACT" ||
        (tx?.code !== 0 && tx?.code !== 1) || operation?.applied !== true ||
        operation.inner?.code !== 0 || operation.inner.name !== "INVOKE_HOST_FUNCTION_SUCCESS") invalid();
    resultText(row);
  }
}

export function invocationResultSummary(ledger, hash, calls) {
  const tx = ledger.transaction_results?.[hash];
  return calls.map(({position}) => {
    const operation = ledger.transaction_operation_results?.[hash]?.[position];
    const prefix = "Operation " + position + " return: ";
    if (tx?.code < 0 || operation?.applied === false) {
      return prefix + "Not applied — no committed return value";
    }
    const row = ledger.transaction_invocation_results?.[hash];
    if (position === 0 && row) return prefix + resultText(row);
    return prefix + "Unavailable in this index — consult source XDR";
  });
}
