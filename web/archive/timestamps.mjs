import {strictManifest} from "../manifest.mjs";

const schema = "stellar-testnet-archive-timestamps-v1";
const maxCloseTime = 253402300799;

export function formatTimestampBounds(data) {
  if (!data || data.schema !== schema) throw new Error("Invalid archive timestamp summary.");
  const {earliest_close_time: earliest, latest_close_time: latest} = data;
  if (earliest === null && latest === null) {
    return {earliest: "No archived ledgers", latest: "No archived ledgers"};
  }
  const valid = value => Number.isSafeInteger(value) && value >= 0 && value <= maxCloseTime;
  if (!valid(earliest) || !valid(latest) || earliest > latest) {
    throw new Error("Invalid archive timestamp bounds.");
  }
  const format = value => new Date(value * 1000).toISOString().replace(".000Z", "Z");
  return {earliest: format(earliest), latest: format(latest)};
}

export async function loadTimestampBounds(fetchSummary = fetch) {
  const response = await fetchSummary(new URL("../archive-timestamps.json", import.meta.url),
    {cache: "no-store", redirect: "error"});
  if (!response.ok) throw new Error("Archive timestamp summary unavailable.");
  const raw = await response.text();
  if (raw.length > 4096) throw new Error("Archive timestamp summary exceeds limit.");
  return formatTimestampBounds(strictManifest(raw));
}

export async function showTimestampBounds(earliest, latest, status, fetchSummary = fetch) {
  try {
    const bounds = await loadTimestampBounds(fetchSummary);
    earliest.textContent = bounds.earliest;
    latest.textContent = bounds.latest;
    status.textContent = "Published archive timestamp summary.";
  } catch {
    earliest.textContent = latest.textContent = "Unavailable";
    status.textContent = "No valid hosted archive timestamp summary is available.";
  }
}

if (typeof document !== "undefined") {
  showTimestampBounds(document.getElementById("archive-earliest"),
    document.getElementById("archive-latest"), document.getElementById("archive-timestamps-status"));
}
