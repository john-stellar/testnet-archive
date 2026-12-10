import {parseQuery} from "../search/search.mjs";
import {contractStorage, validateContractStorage} from "./contract-storage.mjs";
import {contractLifecycle, validateContractLifecycle} from "./contract-lifecycle.mjs";
import {hostFunctionName} from "../operation/operation-host-functions.mjs";
import {invocationArgumentSummary} from "../invocation/invocation-arguments.mjs";
import {invocationResultSummary} from "../invocation/invocation-results.mjs";
import {contractDiagnostics, contractEvents, diagnosticAvailability} from "./contract-events.mjs";
import {contractAuthorizationSummary} from "./contract-authorization.mjs";
import {contractCreationActivity, validateContractDeployments} from "./contract-deployments.mjs";

export function contractAddress(value) {
  try {
    const parsed = parseQuery(value);
    if (parsed.address?.startsWith("C")) return parsed.address;
  } catch { /* use the contract-specific error */ }
  throw new Error("Enter a valid Stellar C contract address.");
}

export function validateContractActivity(ledger, validAddress) {
  validateContractDeployments(ledger, validAddress);
  validateContractStorage(ledger, validAddress);
  validateContractLifecycle(ledger, validAddress);
  if (!Object.hasOwn(ledger, "transaction_contract_addresses")) return;
  const map = ledger.transaction_contract_addresses;
  const invalid = () => { throw new Error("Invalid transaction contract references in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map) || !Array.isArray(ledger.contract_addresses)) invalid();
  const counts = new Map(), addresses = new Set(ledger.contract_addresses);
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, refs] of Object.entries(map)) {
    if (counts.get(hash) !== 1 || !Array.isArray(refs) || new Set(refs).size !== refs.length ||
        refs.some(ref => typeof ref !== "string" || !ref.startsWith("C") ||
          !validAddress(ref) || !addresses.has(ref))) invalid();
  }
}

// Only direct submitted calls with the exact target count as invocation evidence.
// Argument, authorization, and diagnostic references alone do not establish a call.
export function contractInvocations(ledger, hash, address) {
  const types = ledger.transaction_operations?.[hash];
  const hosts = ledger.transaction_operation_host_functions?.[hash];
  const invocations = [];
  let complete = Array.isArray(types);
  for (let position = 0; position < (types?.length ?? 0); position++) {
    if (types[position] !== "INVOKE_HOST_FUNCTION") continue;
    const host = hosts?.[position];
    if (!host) {
      complete = false;
      continue;
    }
    if (host.kind === "HOST_FUNCTION_TYPE_INVOKE_CONTRACT" &&
        host.target_type === "SC_ADDRESS_TYPE_CONTRACT" && host.target === address) {
      invocations.push({position, functionHex:host.function_hex, name:hostFunctionName(host.function_hex),
        argumentCount:host.argument_count, arguments:host.arguments});
    }
  }
  return {invocations, complete};
}

export function contractInvocationSummary(row) {
  if (!row.hash) return "—";
  const {invocations, complete} = row.invocationDetails;
  const names = invocations.map(call => "Operation " + call.position + ": " + call.name);
  if (!complete) names.push("Invocation metadata incomplete — regenerate from XDR");
  return names.join("; ") || "No recorded direct invocation";
}

export function contractArgumentSummary(row) {
  if (!row.hash) return "—";
  const {invocations, complete} = row.invocationDetails;
  const details = invocations.map(call => "Operation " + call.position + ": " +
    invocationArgumentSummary(call.argumentCount,call.arguments));
  if (!complete) details.push("Invocation metadata incomplete — regenerate from XDR");
  return details.join("; ") || "No recorded direct invocation";
}

function* sourceRows(index, ordinal, address, cursor) {
  const first = index.ledgers[0].sequence;
  let end = index.ledgers.length - 1;
  if (cursor) {
    if (index.reset_date > cursor.reset) return;
    if (index.reset_date === cursor.reset) {
      end = Math.min(end, cursor.sequence - first - (ordinal < cursor.ordinal ? 1 : 0));
    }
  }
  for (let i = end; i >= 0; i--) {
    const ledger = index.ledgers[i];
    const ledgerReference = ledger.contract_addresses?.includes(address);
    if (!ledgerReference && !ledger.transaction_operation_host_functions && !ledger.transaction_contract_events && !ledger.transaction_contract_diagnostics) continue;
    const common = {reset:index.reset_date, sequence:ledger.sequence, ordinal,
      source:index.source_uri, digest:index.artifact_sha256};
    const resume = cursor && index.reset_date === cursor.reset &&
      ledger.sequence === cursor.sequence && ordinal === cursor.ordinal;
    const map = ledger.transaction_contract_addresses;
    const lifecycle = contractLifecycle(ledger,address);
    if (!resume && ledgerReference) yield {...common, position:-1, hash:null, result:null,
      lifecycle:lifecycle?.get(null) ?? (lifecycle ? [] : null),
      kind:"Ledger reference", complete:ledger.transaction_hashes.length === Object.keys(map ?? {}).length};
    for (let position = resume ? cursor.position + 1 : 0; position < ledger.transaction_hashes.length; position++) {
      const hash = ledger.transaction_hashes[position].toLowerCase();
      const invocationDetails = contractInvocations(ledger, hash, address);
      const creation = contractCreationActivity(ledger, hash, address);
      const events = contractEvents(ledger,hash,address);
      const diagnostics = contractDiagnostics(ledger,hash,address);
      const storage = contractStorage(ledger,hash,address);
      const lifecycleChanges = lifecycle?.get(hash) ?? (lifecycle ? [] : null);
      if (!map?.[hash]?.includes(address) && !invocationDetails.invocations.length && !creation.length && !events?.length && !diagnostics?.length && !storage?.length && !lifecycleChanges?.length) continue;
      yield {...common, position, hash, kind:creation.length ? "Creation / deployment activity" : "Transaction reference",
        events, diagnostics, storage, lifecycle:lifecycleChanges, diagnosticAvailability:diagnosticAvailability(ledger,hash), invocationDetails, invocationReturns:invocationResultSummary(ledger,hash,invocationDetails.invocations),
        authorization:contractAuthorizationSummary(ledger,hash),
        result:ledger.transaction_results?.[hash] ?? null, ...(creation.length ? {creation} : {})};
    }
  }
}

export function contractActivityPage(indexes, value, cursor = null, limit = 50) {
  const address = contractAddress(value);
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) throw new Error("Invalid contract page size.");
  const streams = indexes.map((index, ordinal) => sourceRows(index, ordinal, address, cursor));
  const heads = streams.map(stream => stream.next().value);
  const rows = [];
  while (rows.length < limit) {
    let best = -1;
    for (let i = 0; i < heads.length; i++) {
      const row = heads[i], current = heads[best];
      if (row && (!current || row.reset > current.reset ||
          (row.reset === current.reset && row.sequence > current.sequence))) best = i;
    }
    if (best === -1) break;
    rows.push(heads[best]);
    heads[best] = streams[best].next().value;
  }
  const last = rows.at(-1);
  return {rows, nextCursor:last && heads.some(Boolean) ? {
    reset:last.reset, sequence:last.sequence, ordinal:last.ordinal, position:last.position
  } : null};
}

export function contractReferenceStatus(row) {
  if (!row.hash) return row.complete ? "Ledger-wide reference" : "Ledger-wide reference; transaction metadata incomplete";
  let status = "Transaction outcome unavailable";
  if (row.result) {
    status = (row.result.code === 0 || row.result.code === 1 ? "Successful transaction" :
      row.result.code < 0 ? "Failed transaction" : "Unknown transaction outcome") +
      " · " + row.result.name + " (" + row.result.code + ")";
  }
  return [status, ...(row.creation ?? []), ...(row.invocationReturns ?? []), ...(row.authorization ?? [])].join("; ");
}
