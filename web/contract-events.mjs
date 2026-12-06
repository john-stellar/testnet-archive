import {decodeInvocationResult} from "./invocation-results.mjs";

const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const position = value => Number.isSafeInteger(value) && value >= 0 && value <= 4294967295;
const invalid = () => { throw new Error("Invalid contract event in search index."); };

function valueText(value) {
  if (!object(value)) invalid();
  if (Object.keys(value).length === 1 && Object.hasOwn(value,"xdr_hex")) {
    const raw = value.xdr_hex;
    if (typeof raw !== "string" || raw.length < 8 || raw.length % 8 !== 0 ||
        /[^a-f0-9]/.test(raw)) invalid();
    // Large values stay byte-exact in the local file. Do not allocate or
    // recursively decode an arbitrarily large SCVal just to render a preview.
    if (raw.length > 1024) return "Oversized XDR: " + raw.length / 2 +
      " bytes; full original XDR retained in local index";
    try { return decodeInvocationResult(raw); } catch { invalid(); }
  }
  if (Object.keys(value).length !== 3 || typeof value.type !== "string" ||
      !/^SCV_[A-Z0-9_]{1,64}$/.test(value.type) ||
      !Number.isSafeInteger(value.xdr_bytes) || value.xdr_bytes <= 512 || value.xdr_bytes % 4 ||
      typeof value.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(value.sha256)) invalid();
  return value.type + " (oversized XDR: " + value.xdr_bytes + " bytes; SHA-256: " + value.sha256 + "; original value XDR unavailable in this event projection — regenerate from source)";
}

export function validateContractEvents(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_contract_events")) return;
  const map = ledger.transaction_contract_events;
  if (!object(map)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses ?? []);
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key,(counts.get(key) ?? 0) + 1);
  }
  for (const [hash,events] of Object.entries(map)) {
    if (counts.get(hash) !== 1 || !Array.isArray(events)) invalid();
    let previous = -1;
    for (const event of events) {
      if (!object(event) || typeof event.address !== "string" || !event.address.startsWith("C") ||
          !validAddress(event.address) || !addresses.has(event.address) ||
          !position(event.event_index) || event.event_index <= previous ||
          ![0,1].includes(event.type) || !position(event.source_index) ||
          !Array.isArray(event.topics)) invalid();
      if (event.source === "operation") {
        if (!position(event.operation_index) || event.stage !== null) invalid();
      } else if (event.source === "transaction") {
        if (event.operation_index !== null || ![0,1,2].includes(event.stage)) invalid();
      } else if (event.source !== "soroban" || event.operation_index !== null || event.stage !== null) invalid();
      previous = event.event_index;
      for (const topic of event.topics) valueText(topic);
      valueText(event.data);
    }
  }
}

export function contractEvents(ledger, hash, address) {
  const events = ledger.transaction_contract_events?.[hash];
  return Array.isArray(events) ? events.filter(event => event.address === address) : null;
}

export function contractEventSummary(row) {
  if (!row.hash) return "—";
  if (row.events === null || row.events === undefined) return "Event metadata unavailable — regenerate from XDR";
  if (!row.events.length) return "No recorded events from this contract";
  // Keep the activity cell bounded; the local index retains every event and topic.
  const lines = row.events.slice(0,16).map(event => {
    const origin = event.source === "operation" ? "operation " + event.operation_index :
      event.source === "transaction" ? "transaction stage " + event.stage : "Soroban metadata";
    const topics = event.topics.slice(0,16).map((topic,i) => "Topic " + i + ": " + valueText(topic));
    if (event.topics.length > 16) topics.push("Showing 16 of " + event.topics.length + " topics");
    return "Event " + event.event_index + " (" + (event.type === 0 ? "system" : "contract") +
      ", " + origin + ", source index " + event.source_index + "): " +
      (topics.join("; ") || "No topics") + "; Data: " + valueText(event.data);
  });
  if (row.events.length > 16) lines.push("Showing 16 of " + row.events.length + " events; consult local index/source XDR");
  return lines.join(" | ");
}
