// Decode only the bounded XDR unions retained in the local index. Keep
// uint64/int64 values exact and never treat untrusted memo bytes as markup.
const unavailable = "Unavailable in this index — regenerate from XDR";
const invalid = () => { throw new Error("Invalid transaction memo or preconditions in search index."); };
const hex = bytes => Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");

function reader(value, maxBytes) {
  if (typeof value !== "string" || value.length < 8 || value.length > maxBytes * 2 ||
      value.length % 8 !== 0 || !/^[0-9a-f]+$/i.test(value)) invalid();
  const bytes = Uint8Array.from(value.match(/../g), byte => parseInt(byte, 16));
  const view = new DataView(bytes.buffer);
  let pos = 0;
  function take(n) {
    if (pos + n > bytes.length) invalid();
    const start = pos;
    pos += n;
    return start;
  }
  const u32 = () => view.getUint32(take(4));
  const u64 = () => view.getBigUint64(take(8)).toString();
  const i64 = () => view.getBigInt64(take(8)).toString();
  const fixed = n => bytes.subarray(take(n), pos);
  function opaque(max) {
    const size = u32();
    if (size > max) invalid();
    const data = fixed(size);
    if (fixed((4 - size % 4) % 4).some(byte => byte !== 0)) invalid();
    return data;
  }
  function optional(read) {
    const present = u32();
    if (present > 1) invalid();
    return present ? read() : null;
  }
  return {u32, u64, i64, fixed, opaque, optional,
    end() { if (pos !== bytes.length) invalid(); }};
}

function memoDetails(value) {
  const r = reader(value, 36);
  let description;
  switch (r.u32()) {
    case 0: description = "None"; break;
    case 1: {
      const bytes = r.opaque(28);
      try {
        const text = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(bytes);
        // Escape formatting controls and retain the exact bytes alongside text.
        const quoted = JSON.stringify(text).replace(/[\u007f-\u009f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g,
          char => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"));
        description = "Text: " + quoted + " (hex: " + (hex(bytes) || "empty") + ")";
      } catch {
        description = "Text (non-UTF-8 bytes): " + hex(bytes);
      }
      break;
    }
    case 2: description = "ID: " + r.u64(); break;
    case 3: description = "Hash: " + hex(r.fixed(32)); break;
    case 4: description = "Return hash: " + hex(r.fixed(32)); break;
    default: invalid();
  }
  r.end();
  return ["Memo", description];
}

function preconditionDetails(value) {
  const r = reader(value, 272);
  const rows = [];
  function timeBounds() {
    const min = r.u64(), max = r.u64();
    return min + " to " + (max === "0" ? "unbounded (0)" : max);
  }
  function ledgerBounds() {
    const min = r.u32(), max = r.u32();
    return min + " to " + (max === 0 ? "unbounded (0)" : max + " (exclusive)");
  }
  function signer() {
    const type = r.u32();
    const names = ["Ed25519", "Pre-authorized transaction", "Hash-X", "Ed25519 signed payload"];
    if (type >= names.length) invalid();
    const key = hex(r.fixed(32));
    return names[type] + ": " + key + (type === 3 ? " · Payload (hex): " + (hex(r.opaque(64)) || "empty") : "");
  }
  switch (r.u32()) {
    case 0: rows.push(["Preconditions", "None"]); break;
    case 1:
      rows.push(["Preconditions", "Time bounds"], ["Time bounds (Unix seconds)", timeBounds()]);
      break;
    case 2: {
      rows.push(["Preconditions", "V2"],
        ["Time bounds (Unix seconds)", r.optional(timeBounds) ?? "None"],
        ["Ledger bounds", r.optional(ledgerBounds) ?? "None"],
        ["Minimum sequence number", r.optional(r.i64) ?? "None"],
        ["Minimum sequence age (seconds)", r.u64()],
        ["Minimum sequence ledger gap", String(r.u32())]);
      const count = r.u32();
      if (count > 2) invalid();
      for (let i = 0; i < count; i++) rows.push(["Extra signer " + (i + 1), signer()]);
      if (!count) rows.push(["Extra signers", "None"]);
      break;
    }
    default: invalid();
  }
  r.end();
  return rows;
}

export function transactionConditionDetails(details) {
  if (details == null) return [["Memo", unavailable], ["Preconditions", unavailable]];
  if (typeof details !== "object" || Array.isArray(details)) invalid();
  return [memoDetails(details.memo_xdr), ...preconditionDetails(details.preconditions_xdr)];
}

export function validateTransactionConditions(ledger) {
  if (!Object.hasOwn(ledger, "transaction_memo_preconditions")) return;
  const details = ledger.transaction_memo_preconditions;
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  const hashes = new Set(ledger.transaction_hashes.map(hash => hash.toLowerCase()));
  for (const [hash, value] of Object.entries(details)) {
    if (!hashes.has(hash) || value == null) invalid();
    transactionConditionDetails(value);
  }
}
