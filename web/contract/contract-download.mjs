import {contractAddress, contractInvocations} from "./contract-activity.mjs";
import {contractDiagnostics, contractEvents, diagnosticAvailability} from "./contract-events.mjs";
import {contractCreationActivity} from "./contract-deployments.mjs";

// Export one validated local index observation, not a reconstructed execution
// trace. Keep overlapping sources separate and never join across reset dates.
export function contractRecordExport(index, sequence, position, value) {
  const address = contractAddress(value);
  const ledger = index?.ledgers?.[sequence - (index?.ledgers?.[0]?.sequence ?? NaN)];
  if (!ledger || ledger.sequence !== sequence || !Number.isInteger(position) ||
      position < 0 || position >= ledger.transaction_hashes.length) {
    throw new Error("A matching transaction observation is required.");
  }
  const hash = ledger.transaction_hashes[position].toLowerCase();
  const unique = ledger.transaction_hashes.filter(item => item.toLowerCase() === hash).length === 1;
  const calls = unique ? contractInvocations(ledger,hash,address) : {invocations:[],complete:false};
  const events = unique ? contractEvents(ledger,hash,address) : null;
  const diagnostics = unique ? contractDiagnostics(ledger,hash,address) : null;
  if (!ledger.transaction_contract_addresses?.[hash]?.includes(address) &&
      !calls.invocations.length && !events?.length && !diagnostics?.length &&
      !contractCreationActivity(ledger,hash,address).length &&
      !ledger.transaction_contract_storage?.[hash]?.some(row => row.address === address) &&
      !ledger.contract_lifecycle?.some(row => row.transaction_hash === hash && row.address === address)) {
    throw new Error("No matching contract transaction observation.");
  }
  return {
    schema:"stellar-testnet-contract-record-v1",
    network:"Testnet",
    reset_date:index.reset_date,
    ledger_sequence:sequence,
    transaction_hash:hash,
    transaction_position:position,
    contract_address:address,
    source_uri:index.source_uri,
    artifact_sha256:index.artifact_sha256,
    verification:"not_checked",
    scope:"One selected local search index observation; not independently verified or complete history. Null means unavailable, not absent. Events and diagnostics are distinct; diagnostics are not committed effects. Invocations are direct submitted calls, not an execution trace. Authorization and oversized return projections may be incomplete. Transaction-wide XDR can contain other contracts and supplies original arguments and metadata when available.",
    transaction_hash_unique:unique,
    transaction_result:unique ? ledger.transaction_results?.[hash] ?? null : null,
    events,
    diagnostics,
    diagnostic_availability:unique ? diagnosticAvailability(ledger,hash) : {state:"unavailable"},
    invocation_metadata_complete:calls.complete,
    invocations:calls.invocations.map(call => ({
      operation_index:call.position,
      function_name:call.name,
      submitted_host_function:ledger.transaction_operation_host_functions[hash][call.position],
      operation_result:ledger.transaction_operation_results?.[hash]?.[call.position] ?? null,
      operation_xdr:ledger.transaction_operation_raw?.[hash]?.[call.position]?.operation_xdr ?? null,
      submitted_authorization_preview:ledger.transaction_operation_authorizations?.[hash]?.[call.position] ?? null,
      return_value:call.position === 0 ? ledger.transaction_invocation_results?.[hash] ?? null : null
    })),
    transaction_wide_xdr:unique ? ledger.transaction_xdr?.[hash] ?? null : null
  };
}

export function downloadContractRecord(doc,index,sequence,position,address) {
  const data = contractRecordExport(index,sequence,position,address);
  const url = URL.createObjectURL(new Blob([JSON.stringify(data,null,2) + "\n"],{type:"application/json"}));
  const link = doc.createElement("a");
  link.href = url;
  link.download = "contract-record-" + data.reset_date + "-" + sequence + "-" + position +
    "-" + data.contract_address + "-" + data.transaction_hash + ".json";
  try { link.click(); }
  finally { setTimeout(() => URL.revokeObjectURL(url),1000); }
}
