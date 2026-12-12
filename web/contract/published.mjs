import {contractAddress} from "./activity.mjs";
import {validDate} from "../manifest.mjs";
import {MAX_TOTAL_BYTES} from "../search/search.mjs";
import {readContractArchive} from "./archive.mjs";

const schema = "stellar-testnet-published-contracts-v1";
const catalogUrl = new URL("../contract-archives.json", import.meta.url);
const maxCatalogBytes = 1024 * 1024;

async function boundedResponse(url, limit, request) {
  const response = await request(url, {redirect:"error", credentials:"same-origin"});
  if (!response.ok || !response.body) throw new Error("Published contract data unavailable.");
  const length = response.headers.get("Content-Length");
  if (length !== null && Number(length) > limit) throw new Error("Published contract data exceeds its size limit.");
  const reader = response.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > limit) throw new Error("Published contract data exceeds its size limit.");
      chunks.push(value);
    }
  } finally { await reader.cancel(); }
  return new Blob(chunks);
}

export function validatePublishedCatalog(value) {
  if (value?.schema !== schema || !Array.isArray(value.archives) || value.archives.length > 10000)
    throw new Error("Invalid published contract catalog.");
  const seen = new Set();
  for (const entry of value.archives) {
    if (!entry || !validDate(entry.reset) || contractAddress(entry.contract) !== entry.contract ||
        !Number.isSafeInteger(entry.bytes) || entry.bytes < 1 || entry.bytes > MAX_TOTAL_BYTES)
      throw new Error("Invalid published contract entry.");
    const key = entry.reset + "/" + entry.contract;
    if (seen.has(key)) throw new Error("Duplicate published contract identity.");
    seen.add(key);
  }
  return value.archives;
}

export async function findPublishedContracts(address, reset = "", request = fetch) {
  address = contractAddress(address);
  if (reset && !validDate(reset)) throw new Error("Invalid Testnet reset.");
  const blob = await boundedResponse(catalogUrl, maxCatalogBytes, request);
  const entries = validatePublishedCatalog(JSON.parse(await blob.text()));
  return entries.filter(entry => entry.contract === address && (!reset || entry.reset === reset))
    .sort((a,b) => b.reset.localeCompare(a.reset));
}

export function publishedArchiveUrl(entry) {
  validatePublishedCatalog({schema, archives:[entry]});
  return new URL("../contract-archives/" + entry.reset + "/" + entry.contract + ".zip", import.meta.url);
}

export async function loadPublishedContract(entry, request = fetch) {
  const url = publishedArchiveUrl(entry);
  const blob = await boundedResponse(url, entry.bytes, request);
  if (blob.size !== entry.bytes) throw new Error("Published contract archive size mismatch.");
  const bundle = await readContractArchive(blob);
  if (bundle.coverage.contract !== entry.contract || bundle.coverage.reset_date !== entry.reset)
    throw new Error("Published contract archive identity mismatch.");
  return bundle;
}
