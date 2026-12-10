import {strictManifest, validDate, validCaptureTimestamp} from "../manifest.mjs";
import {validateLedgerHeader} from "../ledger/ledger-header-display.mjs";
import {validateHeaderFields} from "../ledger/ledger-header-fields.mjs";
import {validateAccountLifecycle} from "../account/account-lifecycle.mjs";
import {validateContractEvents} from "../contract/contract-events.mjs";
import {validateContractActivity} from "../contract/contract-activity.mjs";
import {validateContractAuthorization} from "../contract/contract-authorization.mjs";
import {validateTransactionXdr} from "../transaction/transaction-xdr.mjs";
import {validateTransactionChanges} from "../transaction/transaction-changes.mjs";
import {validateAccountBalanceChanges} from "../account/account-balance-changes.mjs";
import {validateAccountConfigurationChanges} from "../account/account-configuration-changes.mjs";
import {validateTransactionEnvelopes} from "../transaction/transaction-envelopes.mjs";
import {validateSorobanResources} from "../ledger/ledger-soroban.mjs";
import {validateTransactionConditions} from "../transaction/transaction-conditions.mjs";
import {validateTransactionSignatures} from "../transaction/transaction-signatures.mjs";
import {validateTransactionResults} from "../transaction/transaction-results.mjs";
import {validateTransactionOperations} from "../transaction/transaction-operations.mjs";
import {validateOperationResults} from "../operation/operation-results.mjs";
import {validateInvocationResults} from "../invocation/invocation-results.mjs";
import {validateOperationOffers} from "../operation/operation-offers.mjs";
import {validateOperationTransfers} from "../operation/operation-transfers.mjs";
import {validateOperationTrustlines} from "../operation/operation-trustlines.mjs";
import {validateOperationClaimableBalances} from "../operation/operation-claimable-balances.mjs";

export const MAX_INDEX_BYTES = 32 * 1024 * 1024;
export const MAX_TOTAL_BYTES = 128 * 1024 * 1024;
const hashPattern = /^[0-9a-f]{64}$/i;
const maxLedger = 4294967295;
const base32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function validAddress(value) {
  if (!/^(?:[GC][A-Z2-7]{55}|M[A-Z2-7]{68})$/.test(value)) return false;
  const bytes = [];
  let bits = 0, buffer = 0;
  for (const char of value) {
    buffer = (buffer << 5) | base32.indexOf(char);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((buffer >> bits) & 255);
    }
  }
  const version = {G: 48, M: 96, C: 16}[value[0]];
  // M addresses have one unused trailing bit; reject noncanonical aliases.
  if (bytes[0] !== version || (bits && (buffer & ((1 << bits) - 1)))) return false;
  const payloadEnd = bytes.length - 2;
  // StrKey CRC-16/XMODEM is stored little-endian.
  let crc = 0;
  for (const byte of bytes.slice(0, payloadEnd)) {
    crc ^= byte << 8;
    for (let bit = 0; bit < 8; bit++) {
      crc = ((crc << 1) ^ (crc & 0x8000 ? 0x1021 : 0)) & 0xffff;
    }
  }
  return bytes[payloadEnd] === (crc & 255) && bytes[payloadEnd + 1] === (crc >> 8);
}

const addressFields = {G: "account_addresses", M: "muxed_account_addresses", C: "contract_addresses"};

export function addressField(address) {
  return addressFields[address[0]];
}

export function parseQuery(value) {
  const query = value.trim();
  if (hashPattern.test(query)) return {hash: query.toLowerCase()};
  if (/^[0-9]+$/.test(query)) {
    const sequence = Number(query);
    if (Number.isInteger(sequence) && sequence >= 2 && sequence <= maxLedger) return {sequence};
  }
  if (validAddress(query)) return {address: query};
  throw new Error("Enter a ledger sequence from 2 to 4294967295, a 64-character hexadecimal transaction hash, or a valid Stellar G, M, or C address.");
}

// Fee results and fee-bump bids use signed int64 XDR; keep canonical strings.
function validFee(value) {
  return typeof value === "string" && value.length <= 20 && value.trim() === value &&
    /^(?:0|-?[1-9][0-9]*)$/.test(value) &&
    BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);
}

function validSequenceNumber(value) {
  if (typeof value !== "string" || !/^-?(?:0|[1-9][0-9]{0,18})$/.test(value)) return false;
  const number = BigInt(value);
  return number.toString() === value && number >= -(1n << 63n) && number < (1n << 63n);
}

export function validateIndex(index) {
  if (!index || index.schema !== "stellar-testnet-search-v1" ||
      !validDate(index.reset_date) || typeof index.artifact_sha256 !== "string" ||
      !hashPattern.test(index.artifact_sha256) || typeof index.source_uri !== "string" ||
      !index.source_uri.trim() || !Array.isArray(index.ledgers) || !index.ledgers.length) {
    throw new Error("Invalid search index metadata.");
  }
  if (Object.hasOwn(index, "manifest_sha256") &&
      (typeof index.manifest_sha256 !== "string" || !hashPattern.test(index.manifest_sha256))) {
    throw new Error("Invalid manifest SHA-256 in search index.");
  }
  if (Object.hasOwn(index, "captured_at_utc") && !validCaptureTimestamp(index.captured_at_utc)) {
    throw new Error("Invalid UTC capture timestamp in search index.");
  }
  let previous = null;
  for (const ledger of index.ledgers) {
    if (!ledger || !Number.isInteger(ledger.sequence) || ledger.sequence < 2 ||
        ledger.sequence > maxLedger || (previous !== null && ledger.sequence !== previous + 1) ||
        !Array.isArray(ledger.transaction_hashes) ||
        ledger.transaction_hashes.some(hash => typeof hash !== "string" || !hashPattern.test(hash))) {
      throw new Error("Invalid ledger or transaction hash in search index.");
    }
    // Optional fee rows align with the recorded processing-order hashes.
    if (Object.hasOwn(ledger, "transaction_fees") &&
        (!Array.isArray(ledger.transaction_fees) ||
         ledger.transaction_fees.length !== ledger.transaction_hashes.length ||
         ledger.transaction_fees.some(fee => !fee || typeof fee !== "object" ||
           Array.isArray(fee) ||
           !(fee.fee_bid_stroops === null || validFee(fee.fee_bid_stroops)) ||
           !validFee(fee.fee_charged_stroops)))) {
      throw new Error("Invalid transaction fee in search index.");
    }
    if (Object.hasOwn(ledger, "close_time") && !validCloseTime(ledger.close_time)) {
      throw new Error("Invalid ledger close time in search index.");
    }
    if (Object.hasOwn(ledger, "ledger_header")) validateLedgerHeader(ledger.ledger_header, ledger.sequence);
    const countFields = ["successful_transaction_count", "failed_transaction_count"];
    // Both outcomes must be present together and account for every transaction.
    if (countFields.some(field => Object.hasOwn(ledger, field)) &&
        (!countFields.every(field => Object.hasOwn(ledger, field) &&
          Number.isSafeInteger(ledger[field]) && ledger[field] >= 0) ||
          ledger.successful_transaction_count + ledger.failed_transaction_count !== ledger.transaction_hashes.length)) {
      throw new Error("Invalid transaction outcome counts in search index.");
    }
    // Older indexes omit header hashes; never substitute artifact or transaction hashes.
    for (const field of ["ledger_hash", "previous_ledger_hash"]) {
      if (Object.hasOwn(ledger, field) && (typeof ledger[field] !== "string" ||
          ledger[field].length !== 64 || !hashPattern.test(ledger[field]))) {
        throw new Error("Invalid ledger header hash in search index.");
      }
    }
    // Older v1 indexes omit header commitments; present values must be full hashes.
    for (const field of ["tx_set_hash", "tx_set_result_hash"]) {
      if (Object.hasOwn(ledger, field) &&
          (typeof ledger[field] !== "string" || !hashPattern.test(ledger[field]))) {
        throw new Error("Invalid ledger header hash in search index.");
      }
    }
    // These XDR uint32 values are exact JavaScript integers. Legacy indexes omit them.
    for (const field of ["base_fee", "base_reserve", "max_tx_set_size", "protocol_version"]) {
      if (Object.hasOwn(ledger, field) &&
          (!Number.isInteger(ledger[field]) || ledger[field] < 0 || ledger[field] > maxLedger)) {
        throw new Error("Invalid ledger header parameter in search index.");
      }
    }
    // Optional counts retain compatibility with older and incomplete indexes.
    for (const field of ["operation_count", "event_count"]) {
      if (Object.hasOwn(ledger, field) &&
          (!Number.isSafeInteger(ledger[field]) || ledger[field] < 0)) {
        throw new Error("Invalid ledger activity count in search index.");
      }
    }
    for (const [prefix, field] of Object.entries(addressFields)) {
      const addresses = ledger[field];
      if (Object.hasOwn(ledger, field) && (!Array.isArray(addresses) ||
          addresses.some(address => typeof address !== "string" ||
            !address.startsWith(prefix) || !validAddress(address)))) {
        throw new Error("Invalid address in search index.");
      }
    }
    validateAccountLifecycle(ledger, validAddress);
    validateHeaderFields(ledger);
    for (const key of ["base_fee", "base_reserve", "max_tx_set_size"]) {
      if (ledger.header_fields && Object.hasOwn(ledger, key) && ledger.header_fields[key] !== ledger[key]) {
        throw new Error("Invalid additional ledger header fields in search index.");
      }
    }
    for (const prefix of ["G", "M"]) {
      const field = addressFields[prefix];
      const map = ledger["transaction_" + field];
      if (!Object.hasOwn(ledger, "transaction_" + field)) continue;
      const invalid = () => { throw new Error("Invalid transaction account references in search index."); };
      if (!map || typeof map !== "object" || Array.isArray(map) ||
          !Array.isArray(ledger[field])) invalid();
      const addresses = new Set(ledger[field]), counts = new Map();
      for (const hash of ledger.transaction_hashes) {
        const key = hash.toLowerCase();
        counts.set(key, (counts.get(key) ?? 0) + 1);
      }
      for (const [hash, refs] of Object.entries(map)) {
        if (counts.get(hash) !== 1 || !Array.isArray(refs) ||
            new Set(refs).size !== refs.length || refs.some(ref =>
              typeof ref !== "string" || !ref.startsWith(prefix) ||
              !validAddress(ref) || !addresses.has(ref))) invalid();
      }
    }
    validateContractActivity(ledger, validAddress);
    validateContractEvents(ledger, validAddress);
    validateTransactionXdr(ledger);
    if (Object.hasOwn(ledger, "transaction_sources")) {
      const sources = ledger.transaction_sources;
      if (!sources || typeof sources !== "object" || Array.isArray(sources)) {
        throw new Error("Invalid transaction source metadata in search index.");
      }
      const counts = new Map();
      for (const hash of ledger.transaction_hashes) {
        const key = hash.toLowerCase();
        counts.set(key, (counts.get(key) ?? 0) + 1);
      }
      for (const [hash, metadata] of Object.entries(sources)) {
        if (counts.get(hash) !== 1 || hash !== hash.toLowerCase() || !metadata ||
            typeof metadata.source_account !== "string" ||
            !/^[GM]/.test(metadata.source_account) || !validAddress(metadata.source_account) ||
            !validSequenceNumber(metadata.sequence_number)) {
          throw new Error("Invalid transaction source metadata in search index.");
        }
      }
    }
    validateTransactionEnvelopes(ledger, validAddress);
    validateTransactionConditions(ledger);
    validateTransactionSignatures(ledger);
    validateTransactionResults(ledger);
    validateTransactionOperations(ledger, validAddress);
    validateContractAuthorization(ledger, validAddress);
    validateOperationOffers(ledger, validAddress);
    validateOperationTransfers(ledger, validAddress);
    validateOperationResults(ledger);
    validateInvocationResults(ledger);
    validateOperationTrustlines(ledger, validAddress);
    validateOperationClaimableBalances(ledger, validAddress);
    validateTransactionChanges(ledger);
    validateAccountBalanceChanges(ledger, validAddress);
    validateAccountConfigurationChanges(ledger, validAddress);
    if (Object.hasOwn(ledger, "soroban_resources")) validateSorobanResources(ledger.soroban_resources);
    previous = ledger.sequence;
  }
  if (Object.hasOwn(index, "record_verification")) {
    const evidence = index.record_verification;
    if (!evidence || typeof evidence !== "object" || Array.isArray(evidence) ||
        evidence.xdr !== "canonical-round-trip" || evidence.sequence !== "exact-inclusive-range" ||
        evidence.first !== index.ledgers[0].sequence || evidence.last !== index.ledgers.at(-1).sequence) {
      throw new Error("Invalid record verification evidence in search index.");
    }
  }
  return index;
}

export async function readIndex(file) {
  if (file.size > MAX_INDEX_BYTES) throw new Error("Search index exceeds 32 MiB.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Search index changed while reading.");
  return validateIndex(strictManifest(new TextDecoder("utf-8", {fatal:true}).decode(bytes)));
}

// A reset is part of historical identity, not a property of the hash or address.
export function indexesForReset(indexes, reset = "") {
  if (reset === "") return indexes;
  if (!validDate(reset)) throw new Error("Enter a valid reset date (YYYY-MM-DD).");
  return indexes.filter(index => index.reset_date === reset);
}

export function searchIndexes(indexes, query, reset = "") {
  const parsed = parseQuery(query);
  const matches = [];
  for (const index of indexesForReset(indexes, reset)) {
    for (const ledger of index.ledgers) {
      const addresses = parsed.address ? ledger[addressField(parsed.address)] : null;
      if (parsed.sequence === ledger.sequence ||
          (parsed.hash && ledger.transaction_hashes.some(hash => hash.toLowerCase() === parsed.hash)) ||
          (parsed.address && addresses?.includes(parsed.address))) {
        matches.push({
          reset: index.reset_date, sequence: ledger.sequence,
          ...(Object.hasOwn(ledger, "close_time") ? {closeTime: ledger.close_time} : {}),
          hash: parsed.hash || "", ...(parsed.address ? {address: parsed.address} : {}),
          transactions: ledger.transaction_hashes.length,
          source: index.source_uri, digest: index.artifact_sha256,
          verification: "Not checked — index only"
        });
      }
    }
  }
  return matches.sort((a, b) => a.reset.localeCompare(b.reset) || a.sequence - b.sequence);
}

// Preserve every source observation, but list each matching reset only once.
export function matchingResets(matches) {
  const groups = new Map();
  for (const match of matches) {
    if (!groups.has(match.reset)) groups.set(match.reset, {reset: match.reset, observations: 0, ledgers: new Set()});
    const group = groups.get(match.reset);
    group.observations++;
    group.ledgers.add(match.sequence);
  }
  return [...groups.values()].sort((a, b) => a.reset.localeCompare(b.reset)).map(group => ({
    reset: group.reset, observations: group.observations, ledgerCount: group.ledgers.size
  }));
}

const maxCloseTime = 18446744073709551615n;
const maxResults = 500;

function validCloseTime(value) {
  return (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) ||
    (typeof value === "string" && /^(0|[1-9][0-9]{0,19})$/.test(value) &&
      BigInt(value).toString() === value && BigInt(value) <= maxCloseTime);
}

function optionalInteger(value, min, label) {
  if (value === "") return null;
  if (typeof value !== "string" || !/^[0-9]{1,10}$/.test(value) ||
      Number(value) < min || Number(value) > maxLedger) {
    throw new Error("Enter a valid " + label + " from " + min + " to " + maxLedger + ".");
  }
  return Number(value);
}

function utcSeconds(value) {
  if (value === "") return null;
  // datetime-local controls have no zone; the form explicitly labels them UTC.
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(value) ||
      !validDate(value.slice(0, 10))) throw new Error("Enter a valid UTC close time.");
  const full = value.length === 16 ? value + ":00" : value;
  const date = new Date(full + "Z");
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 19) !== full) {
    throw new Error("Enter a valid UTC close time.");
  }
  return BigInt(date.getTime() / 1000);
}

export function formatCloseTime(value) {
  if (value === undefined) return "Unknown";
  const seconds = BigInt(value);
  // Keep uint64 XDR values exact even beyond JavaScript's calendar range.
  if (seconds > 8640000000000n) return value + " Unix seconds";
  return new Date(Number(seconds) * 1000).toISOString();
}

export function ledgerFilter({sequence = "", from = "", to = "", protocol = ""} = {}) {
  const seq = optionalInteger(sequence, 2, "ledger sequence");
  const version = optionalInteger(protocol, 0, "protocol version");
  const start = utcSeconds(from), end = utcSeconds(to);
  if (start !== null && end !== null && start > end) throw new Error("UTC close-time range must be ordered.");
  return ledger => {
    if (seq !== null && ledger.sequence !== seq) return "excluded";
    const time = ledger.close_time === undefined ? null : BigInt(ledger.close_time);
    if (version !== null && ledger.protocol_version !== undefined && ledger.protocol_version !== version) return "excluded";
    if (time !== null && ((start !== null && time < start) || (end !== null && time > end))) return "excluded";
    if ((version !== null && ledger.protocol_version === undefined) ||
        ((start !== null || end !== null) && time === null)) return "unknown";
    return "match";
  };
}

export function filterLedgers(indexes, {reset = "", ...filters} = {}) {
  const scoped = indexesForReset(indexes, reset);
  const classify = ledgerFilter(filters);
  const matches = [];
  let missing = 0, total = 0;
  // Bound the rendered rows and retain a count of omitted observations.
  // Ordering is deterministic by reset and input index, then ledger sequence.
  for (const index of [...scoped].sort((a, b) => a.reset_date.localeCompare(b.reset_date))) {
    for (const ledger of index.ledgers) {
      const classification = classify(ledger);
      if (classification === "excluded") continue;
      if (classification === "unknown") {
        missing++;
        continue;
      }
      total++;
      if (matches.length < maxResults) matches.push({
        reset: index.reset_date, sequence: ledger.sequence,
        closeTime: formatCloseTime(ledger.close_time),
        protocol: ledger.protocol_version ?? "Unknown",
        transactions: ledger.transaction_hashes.length,
        source: index.source_uri, digest: index.artifact_sha256,
        verification: "Not checked — index only"
      });
    }
  }
  return {matches, missing, total, scopedCount: scoped.length};
}
