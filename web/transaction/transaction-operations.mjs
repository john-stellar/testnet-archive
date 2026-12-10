import {validateOperationTransfers} from "../operation/operation-transfers.mjs";
import {validateOperationConfiguration} from "../operation/operation-configuration.mjs";
import {validateOperationHostFunctions} from "../operation/operation-host-functions.mjs";
import {validateRawOperations} from "../operation/operation-raw.mjs";

// Preserve the envelope vector exactly, including repeated operation types.
export function validateTransactionOperations(ledger, validAddress) {
  validateOperationAccounts(ledger, validAddress);
  validateOperationTransfers(ledger, validAddress);
  validateOperationConfiguration(ledger, validAddress);
  validateOperationHostFunctions(ledger, validAddress);
  validateRawOperations(ledger);
  if (!Object.hasOwn(ledger, "transaction_operations")) return;
  const details = ledger.transaction_operations;
  const invalid = () => { throw new Error("Invalid transaction operations in search index."); };
  if (!details || typeof details !== "object" || Array.isArray(details)) invalid();
  const counts = new Map();
  for (const value of ledger.transaction_hashes) {
    const hash = value.toLowerCase();
    counts.set(hash, (counts.get(hash) ?? 0) + 1);
  }
  for (const [hash, operations] of Object.entries(details)) {
    if (counts.get(hash) !== 1 || !Array.isArray(operations) || operations.length > 100 ||
        operations.some(type => typeof type !== "string" || !/^[A-Z][A-Z0-9_]{0,63}$/.test(type))) invalid();
  }
}

export function transactionOperationDetails(operations) {
  const label = "Submitted operations (original order)";
  if (operations == null) return [[label, "Unavailable in this index — regenerate from XDR"]];
  return [[label, operations.length === 0 ? "None" : operations.length],
    ...operations.map((type, index) => ["Operation " + index + " (zero-based)", type])];
}

function validateOperationAccounts(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_operation_accounts")) return;
  const map = ledger.transaction_operation_accounts;
  const invalid = () => { throw new Error("Invalid operation accounts in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map)) invalid();
  for (const [hash, vectors] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vectors) || vectors.length !== types.length) invalid();
    for (const addresses of vectors) {
      if (!Array.isArray(addresses) || new Set(addresses).size !== addresses.length ||
          addresses.some(value => typeof value !== "string" || !/^[GM]/.test(value) ||
            !validAddress(value))) invalid();
    }
  }
}
