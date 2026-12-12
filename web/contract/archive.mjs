import {readIndex, MAX_INDEX_BYTES, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {validDate} from "../manifest.mjs";
import {contractAddress} from "./activity.mjs";
import {crc32} from "../verification/evidence.mjs";

const decoder = new TextDecoder("utf-8", {fatal:true});
const indexName = /^ledgers\/\d+\/ledger-\d+\.search\.json$/;
const snapshotNames = ["coverage.json","invocations.json", ...["stellar-expert/","archive/"].flatMap(prefix =>
  ["contract","storage","events","versions"].map(name => prefix + name + ".json"))];
const invalid = () => { throw new Error("Invalid contract archive ZIP."); };

async function memberBytes(file, offset, compressed, size, method, checksum) {
  const body = file.slice(offset, offset + compressed);
  const bytes = new Uint8Array(size);
  const stream = method === 0 ? body.stream() : body.stream().pipeThrough(new DecompressionStream("deflate-raw"));
  const reader = stream.getReader();
  let position = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      if (position + value.length > size) invalid();
      bytes.set(value,position);
      position += value.length;
    }
    if (position !== size || crc32(bytes) !== checksum) invalid();
    return bytes;
  } finally {
    await reader.cancel();
  }
}

// Read the local members produced by the archive CLI, including the original
// manually captured archive. No paths are extracted to the user's disk.
export async function readContractArchive(file) {
  if (file.size > MAX_TOTAL_BYTES) throw new Error("Contract archive ZIP exceeds 128 MiB.");
  const overview = new Map(), indexes = [], names = new Set();
  let offset = 0, total = 0, directory = false;
  while (offset + 30 <= file.size) {
    const header = new DataView(await file.slice(offset,offset + 30).arrayBuffer());
    const type = header.getUint32(0,true);
    if (type === 0x02014b50) {
      directory = true;
      break;
    }
    const flags = header.getUint16(6,true), method = header.getUint16(8,true);
    if (type !== 0x04034b50 || (flags & ~0x800) || ![0,8].includes(method) || names.size >= 10000) invalid();
    const checksum = header.getUint32(14,true), compressed = header.getUint32(18,true);
    const size = header.getUint32(22,true), nameSize = header.getUint16(26,true);
    const nameStart = offset + 30, dataStart = nameStart + nameSize + header.getUint16(28,true);
    offset = dataStart + compressed;
    if (offset > file.size || !nameSize || nameSize > 256 || (method === 0 && compressed !== size)) invalid();
    const name = decoder.decode(await file.slice(nameStart,nameStart + nameSize).arrayBuffer());
    if (names.has(name)) invalid();
    names.add(name);
    const isIndex = indexName.test(name);
    if (!isIndex && !snapshotNames.includes(name)) continue;
    total += size;
    if (size > MAX_INDEX_BYTES || total > MAX_TOTAL_BYTES) throw new Error("Archive contents exceed browser limits.");
    const contents = await memberBytes(file,dataStart,compressed,size,method,checksum);
    if (isIndex) indexes.push(await readIndex(new Blob([contents])));
    else overview.set(name, JSON.parse(decoder.decode(contents)));
  }
  const coverage = overview.get("coverage.json");
  if (coverage?.snapshot_source !== undefined && coverage.snapshot_source !== "retained-xdr") invalid();
  const prefix = coverage?.snapshot_source === "retained-xdr" ? "archive/" : "stellar-expert/";
  const contract = overview.get(prefix + "contract.json");
  if (!directory || !coverage || !contract || !indexes.length || !validDate(coverage.reset_date) ||
      coverage.network !== "Stellar Testnet" || contractAddress(coverage.contract) !== contract.contract ||
      indexes.some(index => index.reset_date !== coverage.reset_date) ||
      indexes.length !== (coverage.search_indexes ?? coverage.indexed_ledgers) ||
      new Set(indexes.flatMap(index => index.ledgers.map(ledger => ledger.sequence))).size !== coverage.indexed_ledgers) invalid();
  const storage = overview.get(prefix + "storage.json");
  const events = overview.get(prefix + "events.json");
  const versions = overview.get(prefix + "versions.json");
  if (![storage, events, versions].every(Array.isArray) ||
      storage.some(entry => entry?.owner !== coverage.contract || typeof entry.key !== "string" ||
        typeof entry.value !== "string" || typeof entry.durability !== "string")) invalid();
  if (prefix === "archive/") {
    const state = coverage.state_replay;
    if (!state || !["available","unavailable","unsupported","not_applicable"].includes(state.status) ||
        !Number.isInteger(state.first_ledger) || !Number.isInteger(state.last_ledger) ||
        state.first_ledger < 2 || state.last_ledger < state.first_ledger ||
        state.last_ledger > 4294967295 || typeof state.complete_history !== "boolean" ||
        typeof state.live_state_complete !== "boolean" ||
        (state.status !== "available" && (storage.length || state.complete_history || state.live_state_complete)) ||
        (state.complete_history && state.first_ledger !== 2) ||
        (state.live_state_complete && !state.complete_history)) invalid();
  }
  const invocations = overview.get("invocations.json");
  if (invocations && (typeof invocations !== "object" || Array.isArray(invocations) ||
      Object.entries(invocations).some(([key,args]) => !/^\d+\/[a-f0-9]{64}\/\d+$/.test(key) ||
        !Array.isArray(args) || args.some(value => typeof value !== "string")))) invalid();
  return {coverage, contract, storage, events, versions, indexes, invocations};
}
