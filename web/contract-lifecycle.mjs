const uint = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const hash = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const scopes = new Set(["fee_processing","transaction_before","operation","transaction_after",
  "post_transaction_fee_processing","upgrade"]);
const kinds = new Set(["ttl_created","ttl_updated","ttl_removed","ttl_restored","restored_data",
  "evicted_data","evicted_ttl"]);
const invalid = () => { throw new Error("Invalid contract lifecycle in search index."); };

export function validateContractLifecycle(ledger,validAddress) {
  if (!Object.hasOwn(ledger,"contract_lifecycle")) return;
  if (!Array.isArray(ledger.contract_lifecycle)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses ?? []);
  for (const raw of ledger.transaction_hashes) {
    const h = raw.toLowerCase();
    counts.set(h,(counts.get(h) ?? 0)+1);
  }
  let stream = -1, change = -1, eviction = -1;
  for (const row of ledger.contract_lifecycle) {
    if (!row || typeof row !== "object" || Array.isArray(row) || Object.keys(row).length !== 12 ||
        typeof row.address !== "string" || !row.address.startsWith("C") ||
        !validAddress(row.address) || !addresses.has(row.address) ||
        ![0,1].includes(row.durability) || !hash(row.key_hash) ||
        typeof row.key_xdr !== "string" || row.key_xdr.length < 88 ||
        row.key_xdr.length % 8 || !/^0000000600000001[0-9a-f]+$/.test(row.key_xdr) ||
        !row.key_xdr.endsWith(row.durability === 1 ? "00000001" : "00000000") ||
        !kinds.has(row.kind) || !uint(row.change_index)) invalid();
    if (row.scope === "eviction") {
      if (!["evicted_data","evicted_ttl"].includes(row.kind) || row.transaction_hash !== null ||
          row.stream_index !== null || row.operation_index !== null || row.change_index <= eviction) invalid();
      eviction = row.change_index;
    } else {
      if (eviction >= 0 || !scopes.has(row.scope) || row.kind.startsWith("evicted_") ||
          !uint(row.stream_index) || row.stream_index < stream ||
          (row.stream_index === stream && row.change_index <= change) ||
          (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null) ||
          (row.scope === "upgrade" ? row.transaction_hash !== null : counts.get(row.transaction_hash) !== 1) ||
          (row.scope === "operation" && ![0,1].includes(ledger.transaction_results?.[row.transaction_hash]?.code))) invalid();
      stream = row.stream_index;
      change = row.change_index;
    }
    const ttlMutation = row.kind.startsWith("ttl_");
    if (ttlMutation ? !(row.before === null || uint(row.before)) : row.before !== null) invalid();
    if (ttlMutation && row.kind !== "ttl_removed" ? !uint(row.after) : row.after !== null) invalid();
  }
}

export function contractLifecycle(ledger,address) {
  if (!Array.isArray(ledger.contract_lifecycle)) return null;
  const byHash = new Map();
  for (const row of ledger.contract_lifecycle) {
    if (row.address !== address) continue;
    if (!byHash.has(row.transaction_hash)) byHash.set(row.transaction_hash,[]);
    byHash.get(row.transaction_hash).push(row);
  }
  return byHash;
}

export function contractLifecycleSummary(row) {
  if (!Array.isArray(row.lifecycle)) return "Lifecycle metadata unavailable — regenerate from XDR";
  if (!row.lifecycle.length) return "No recorded matching lifecycle changes";
  const labels = {ttl_created:"TTL created",ttl_updated:"TTL updated",ttl_removed:"TTL removed",
    ttl_restored:"TTL restored",restored_data:"Contract data restored",evicted_ttl:"TTL key evicted"};
  const lines = row.lifecycle.slice(0,16).map(change=>{
    const label = change.kind === "evicted_data"
      ? (change.durability ? "Persistent data archived (evicted)" : "Temporary data evicted")
      : labels[change.kind];
    const position = change.scope === "eviction" ? "eviction vector position " + change.change_index
      : change.scope + (change.scope === "operation" ? " " + change.operation_index : "") +
        ", stream " + change.stream_index + ", change " + change.change_index;
    const ttl = change.kind.startsWith("ttl_") ? " · Prior live-until ledger: " +
      (change.before ?? "unavailable") + " · Recorded live-until ledger: " +
      (change.after ?? "none (removed)") : "";
    return label + " · " + (change.durability ? "persistent" : "temporary") +
      " · " + position + " · Ledger key SHA-256: " + change.key_hash + ttl;
  });
  if (row.lifecycle.length > 16) lines.push("Showing 16 of " + row.lifecycle.length +
    " recorded lifecycle changes; consult local index/source XDR");
  return lines.join(" | ");
}
