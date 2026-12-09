import {validDate, validateBounds} from "./manifest.mjs";

const PUBLIC_PREFIX = "https://aws-public-blockchain.s3.amazonaws.com/v1.1/stellar/ledgers/testnet/";
const KEY = /^(?:([A-Fa-f0-9]{8})--(\d+)-(\d+)\/)?([A-Fa-f0-9]{8})--(\d+)(?:-(\d+))?\.xdr\.zst(?:d)?$/;
const MAX_LEDGER = 4294967295;

// Match the collector's reset, relative key, and reverse-sequence checks.
// Preserve the exact object name, including case, partition, and suffix.
export function historicalDownload(reset, key) {
  if (!validDate(reset)) throw new Error("Enter a valid Testnet reset date.");
  const match = typeof key === "string" && key.length <= 128 && KEY.exec(key);
  if (!match || match[0] !== key) throw new Error("Enter an exact relative Galexie batch key.");
  const [, partition, lowText, highText, batch, firstText, lastText] = match;
  const first = Number(firstText), last = Number(lastText ?? firstText);
  validateBounds(first, last);
  if (String(first) !== firstText || (lastText !== undefined && String(last) !== lastText)
      || parseInt(batch, 16) !== MAX_LEDGER - first) {
    throw new Error("Invalid batch ledger range or reverse-sequence prefix.");
  }
  if (partition !== undefined) {
    const low = Number(lowText), high = Number(highText);
    if (!(0 <= low && low <= first && last <= high && high <= MAX_LEDGER)
        || parseInt(partition, 16) !== MAX_LEDGER - low) {
      throw new Error("Invalid partition bounds or reverse-sequence prefix.");
    }
  }
  return {reset, key, first, last, url: PUBLIC_PREFIX + reset + "/" + key};
}

// The landing page is a stable, reset-qualified reference, independent of
// expiring signatures. The upstream object can still disappear or change.
export function shareDownload(page, reset, key) {
  historicalDownload(reset, key);
  let url;
  try { url = new URL(page); }
  catch { throw new Error("A permanent download reference requires an HTTP(S) explorer page."); }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new Error("A permanent download reference requires an HTTP(S) explorer page.");
  }
  // Preserve an existing download page on a mounted static deployment, but
  // use the canonical root route when linking from other or nested views.
  if (!url.pathname.endsWith("/downloads.html")) url.pathname = "/downloads.html";
  // Carry only the stable identity, never access tokens from the current page.
  url.search = new URLSearchParams({reset, key}).toString();
  url.hash = "";
  return url.href;
}

export function readDownload(search) {
  const params = new URLSearchParams(search);
  if (!params.size) return null;
  if (params.size !== 2 || params.getAll("reset").length !== 1 || params.getAll("key").length !== 1) {
    throw new Error("A download link must contain exactly one reset and one key.");
  }
  return historicalDownload(params.get("reset"), params.get("key"));
}

// Reuse the canonical download reference so nested routes, fragments, signed
// page parameters, and malformed schemes cannot leak into retained links.
export function retainedDownloadHref(page, reset, key) {
  const url = new URL(shareDownload(page, reset, key));
  url.pathname = "/api/download";
  return url.href;
}

// Recover the original object identifier only from an exact canonical public
// source URI whose reset and batch bounds agree with the index. Do not guess
// keys from ledger sequences, filenames, digests, or replica locations.
export function originalSourceObject(source, reset, first, last) {
  if (!validDate(reset) || typeof source !== "string") return null;
  const prefix = PUBLIC_PREFIX + reset + "/";
  if (!source.startsWith(prefix)) return null;
  const key = source.slice(prefix.length);
  try {
    const object = historicalDownload(reset,key);
    if (object.url !== source || object.first !== first || object.last !== last) return null;
    return reset + "/" + key;
  } catch {
    return null;
  }
}
