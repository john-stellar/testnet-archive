import {decodeInvocationResult} from "../invocation/invocation-results.mjs";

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
  const map = ledger.transaction_contract_events;
  const diagnostics = ledger.transaction_contract_diagnostics;
  const availability = ledger.transaction_diagnostic_availability;
  if (Object.hasOwn(ledger,"transaction_diagnostic_availability") && !object(availability)) invalid();
  if (Object.hasOwn(ledger,"transaction_contract_events") && !object(map)) invalid();
  if (Object.hasOwn(ledger,"transaction_contract_diagnostics") && !object(diagnostics)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses ?? []);
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key,(counts.get(key) ?? 0) + 1);
  }
  for (const [hash,events] of Object.entries(map ?? {})) {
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
  for (const [hash,field] of Object.entries(availability ?? {})) {
    if (counts.get(hash) !== 1 || !object(field) ||
        !["available","unsupported","not_applicable"].includes(field.state)) invalid();
    const rows = diagnostics?.[hash];
    if (field.state === "available") {
      if (!position(field.count) || !Array.isArray(rows) || rows.length > field.count ||
          rows.some(row => !object(row) || !position(row.diagnostic_index) ||
            row.diagnostic_index >= field.count)) invalid();
    } else if (field.count !== null || (rows !== undefined && (!Array.isArray(rows) || rows.length))) invalid();
  }
  for (const [hash,events] of Object.entries(diagnostics ?? {})) {
    if (counts.get(hash) !== 1 || !Array.isArray(events)) invalid();
    let previous = -1;
    for (const event of events) {
      if (!object(event) || typeof event.address !== "string" || !event.address.startsWith("C") ||
          !validAddress(event.address) || !addresses.has(event.address) ||
          !position(event.diagnostic_index) || event.diagnostic_index <= previous ||
          ![0,1,2].includes(event.type) || typeof event.in_successful_contract_call !== "boolean" ||
          !Array.isArray(event.topics)) invalid();
      previous = event.diagnostic_index;
      for (const topic of event.topics) valueText(topic);
      valueText(event.data);
    }
  }
}

export function contractEvents(ledger, hash, address) {
  const events = ledger.transaction_contract_events?.[hash];
  return Array.isArray(events) ? events.filter(event => event.address === address) : null;
}

export function contractDiagnostics(ledger, hash, address) {
  const events = ledger.transaction_contract_diagnostics?.[hash];
  return Array.isArray(events) ? events.filter(event => event.address === address) : null;
}

export function diagnosticAvailability(ledger, hash) {
  const field = ledger.transaction_diagnostic_availability?.[hash];
  if (field) return field;
  // Older indexes may have discarded diagnostics without a contract ID.
  // A nonempty projection proves presence, but cannot establish the total.
  return {state:ledger.transaction_contract_diagnostics?.[hash]?.length ? "recorded" : "unavailable"};
}

function diagnosticSourceSummary(field) {
  if (field?.state === "available") return field.count
    ? "Source diagnostics recorded: yes (" + field.count + " transaction-wide)"
    : "Source diagnostics recorded: none (empty vector; collection setting unknown)";
  if (field?.state === "unsupported") return "Source diagnostic vector unsupported by transaction metadata version";
  if (field?.state === "not_applicable") return "Source diagnostic vector absent (no Soroban metadata)";
  if (field?.state === "recorded") return "Source diagnostics recorded: yes (total unknown; regenerate index)";
  return "Source diagnostic recording unknown — regenerate from XDR";
}

function payloadText(event) {
  const topics = event.topics.slice(0,16).map((topic,i) => "Topic " + i + ": " + valueText(topic));
  if (event.topics.length > 16) topics.push("Showing 16 of " + event.topics.length + " topics");
  return (topics.join("; ") || "No topics") + "; Data: " + valueText(event.data);
}

function diagnosticSummary(events) {
  if (events === null || events === undefined) return "Diagnostic metadata unavailable — regenerate from XDR";
  if (!events.length) return "No recorded diagnostic observations from this contract";
  const lines = events.slice(0,16).map(event =>
    "Diagnostic " + event.diagnostic_index + " (embedded " + ["system","contract","diagnostic"][event.type] +
    " event, successful contract call: " + (event.in_successful_contract_call ? "yes" : "no") +
    "; not committed event evidence): " + payloadText(event));
  if (events.length > 16) lines.push("Showing 16 of " + events.length + " diagnostics; consult local index/source XDR");
  return lines.join(" | ");
}

export function contractEventSummary(row) {
  if (!row.hash) return "—";
  return committedSummary(row.events) + " | " + diagnosticSourceSummary(row.diagnosticAvailability) +
    " | " + diagnosticSummary(row.diagnostics);
}

function committedSummary(events) {
  if (events === null || events === undefined) return "Event metadata unavailable — regenerate from XDR";
  if (!events.length) return "No recorded events from this contract";
  // Keep the activity cell bounded; the local index retains every event and topic.
  const lines = events.slice(0,16).map(event => {
    const origin = event.source === "operation" ? "operation " + event.operation_index :
      event.source === "transaction" ? "transaction stage " + event.stage : "Soroban metadata";
    return "Event " + event.event_index + " (" + (event.type === 0 ? "system" : "contract") +
      ", " + origin + ", source index " + event.source_index + "): " + payloadText(event);
  });
  if (events.length > 16) lines.push("Showing 16 of " + events.length + " events; consult local index/source XDR");
  return lines.join(" | ");
}
