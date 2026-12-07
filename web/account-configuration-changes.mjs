const fields = {
  flags: "Account flags", master_weight: "Master weight", low_threshold: "Low threshold",
  med_threshold: "Medium threshold", high_threshold: "High threshold",
  home_domain_hex: "Home domain (hex)", inflation_destination: "Inflation destination",
  signers: "Signers (key XDR hex and weight)"
};
const scopes = new Set(["fee_processing", "transaction_before", "operation",
  "transaction_after", "post_transaction_fee_processing", "upgrade"]);
const uint = (value, max = 0xffffffff) => Number.isInteger(value) && value >= 0 && value <= max;
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const hex = (value, max) => typeof value === "string" && value.length <= max * 2 &&
  /^(?:[0-9a-f]{2})*$/.test(value);
const fail = () => { throw new Error("Invalid account configuration changes in search index."); };

function signerKey(value) {
  if (!hex(value, 104) || value.length < 72) return false;
  const kind = value.slice(0, 8);
  if (["00000000", "00000001", "00000002"].includes(kind)) return value.length === 72;
  if (kind !== "00000003" || value.length < 80) return false;
  const length = parseInt(value.slice(72, 80), 16);
  return length <= 64 && value.length === 80 + Math.ceil(length / 4) * 8 &&
    /^0*$/.test(value.slice(80 + length * 2));
}

function snapshot(value, validAddress) {
  if (!object(value) || Object.keys(value).length !== Object.keys(fields).length ||
      !uint(value.flags) || !["master_weight", "low_threshold", "med_threshold", "high_threshold"]
        .every(key => uint(value[key], 255)) || !hex(value.home_domain_hex, 32) ||
      !(value.inflation_destination === null || (typeof value.inflation_destination === "string" &&
        value.inflation_destination.startsWith("G") && validAddress(value.inflation_destination))) ||
      !Array.isArray(value.signers) || value.signers.length > 20) fail();
  let previous = "";
  for (const signer of value.signers) {
    if (!object(signer) || Object.keys(signer).length !== 2 || !signerKey(signer.key_xdr) ||
        !uint(signer.weight) || signer.key_xdr <= previous) fail();
    previous = signer.key_xdr;
  }
}

function sameField(key, a, b) {
  if (key !== "signers") return a === b;
  return a.length === b.length && a.every((signer, i) =>
    signer.key_xdr === b[i].key_xdr && signer.weight === b[i].weight);
}

export function validateAccountConfigurationChanges(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "account_configuration_changes")) return;
  const rows = ledger.account_configuration_changes;
  if (!Array.isArray(rows)) fail();
  const counts = new Map();
  for (const raw of ledger.transaction_hashes) {
    const hash = raw.toLowerCase();
    counts.set(hash, (counts.get(hash) ?? 0) + 1);
  }
  let stream = -1, change = -1;
  for (const row of rows) {
    if (!object(row) || Object.keys(row).length !== 8 ||
        typeof row.address !== "string" || !row.address.startsWith("G") || !validAddress(row.address) ||
        !scopes.has(row.scope) || !uint(row.stream_index) || !uint(row.change_index) ||
        row.stream_index < stream || (row.stream_index === stream && row.change_index <= change) ||
        (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null) ||
        (row.scope === "upgrade" ? row.transaction_hash !== null : counts.get(row.transaction_hash) !== 1) ||
        (row.scope === "operation" && ![0, 1].includes(ledger.transaction_results?.[row.transaction_hash]?.code))) fail();
    snapshot(row.after, validAddress);
    if (row.before !== null) {
      snapshot(row.before, validAddress);
      if (Object.keys(fields).every(key => sameField(key, row.before[key], row.after[key]))) fail();
    }
    stream = row.stream_index;
    change = row.change_index;
  }
}

export function accountConfigurationRecord(indexes, reset, address) {
  // Muxed IDs have no independent AccountEntry. Do not silently substitute G.
  if (!address.startsWith("G")) return {rows: [], missing: 0, muxed: true};
  const rows = [];
  let missing = 0;
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    for (const ledger of index.ledgers) {
      if (!Object.hasOwn(ledger, "account_configuration_changes")) { missing++; continue; }
      for (const change of ledger.account_configuration_changes) {
        if (change.address === address) rows.push({...change, sequence: ledger.sequence,
          source: index.source_uri, digest: index.artifact_sha256});
      }
    }
  }
  rows.sort((a, b) => a.sequence - b.sequence);
  return {rows, missing, muxed: false};
}

function format(key, value) {
  if (key === "signers") return value.length
    ? value.map(signer => signer.key_xdr + " (weight " + signer.weight + ")").join(", ") : "None";
  if (value === null) return "None";
  if (key === "home_domain_hex") return value ? "0x" + value : "(empty)";
  return String(value);
}

export function configurationChangeSummary(row) {
  return Object.entries(fields).filter(([key]) => row.before === null ||
    !sameField(key, row.before[key], row.after[key])).map(([key, label]) =>
    label + ": " + (row.before === null ? "prior unavailable" : format(key, row.before[key])) +
    " → " + format(key, row.after[key])).join("; ");
}
