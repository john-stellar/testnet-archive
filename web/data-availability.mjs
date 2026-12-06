import {historicalDownload} from "./downloads.mjs";

export const availabilityLabel = Object.freeze({
  archived: "Archived",
  available: "Available upstream",
  unavailable: "Unavailable upstream",
  unknown: "Unknown / not checked"
});

// Probe only a validated, reset-qualified public object. A HEAD response
// establishes source reachability at the time of the check, not archive
// coverage, byte integrity, or consensus authenticity.
export async function checkUpstream(reset, key, load = fetch, now = () => new Date()) {
  const {url} = historicalDownload(reset, key);
  let state = "unknown";
  try {
    const response = await load(url, {
      method: "HEAD", credentials: "omit", redirect: "error",
      cache: "no-store", referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(15000)
    });
    if (response.status === 200) state = "available";
    else if (response.status === 404 || response.status === 410) state = "unavailable";
  } catch {
    // Network, CORS, permission, and timeout failures are inconclusive.
  }
  return {state, checkedAt: now().toISOString()};
}
