import {strictManifest, validCaptureTimestamp} from "../manifest.mjs";
import {loadArchiveState} from "../archive/state.mjs";

export const serviceKeys = Object.freeze(["explorer", "catalog_api", "retained_downloads"]);
export const maxObservationAge = 30 * 60 * 1000;
const states = new Set(["operational", "degraded", "unavailable", "unknown"]);

export function readObservation(text, now = Date.now()) {
  const value = strictManifest(text);
  if (value?.schema !== "stellar-testnet-service-status-v1" ||
      !validCaptureTimestamp(value.observed_at_utc) ||
      !value.services || typeof value.services !== "object" ||
      Array.isArray(value.services) ||
      Object.keys(value.services).length !== serviceKeys.length ||
      !serviceKeys.every(key => Object.hasOwn(value.services, key) && states.has(value.services[key])) ||
      Object.keys(value).length !== 3) {
    throw new Error("Invalid service observation.");
  }
  const age = now - Date.parse(value.observed_at_utc);
  if (!Number.isFinite(age) || age < 0) throw new Error("Future service observation.");
  return {observed_at_utc: value.observed_at_utc,
    stale: age > maxObservationAge, services: value.services};
}

export function showObservation(render, fetcher = fetch, now = () => Date.now()) {
  return loadArchiveState(new URL("../service-status.json", import.meta.url), {
    load: async (url, options) => {
      const response = await fetcher(url, {
        ...options, credentials: "omit", redirect: "error", cache: "no-store"
      });
      return {ok: response.ok, status: response.status,
        json: () => response.text()};
    },
    parse: text => readObservation(text, now()),
    isEmpty: () => false,
    render
  });
}

export function displayObservation({state, value}) {
  const unknown = Object.fromEntries(serviceKeys.map(key => [key, "Unknown"]));
  if (state !== "ready") return {services: unknown, message: {
    loading: "Loading service observation…",
    unavailable: "No current service observation is available.",
    error: "The published service observation could not be read."
  }[state] || "No current service observation is available."};
  if (value.stale) return {services: unknown,
    message: "Stale observation from " + value.observed_at_utc + "; current service states are unknown."};
  const labels = {operational: "Operational", degraded: "Degraded", unavailable: "Unavailable", unknown: "Unknown"};
  return {message: "Observed at " + value.observed_at_utc + " (UTC).",
    services: Object.fromEntries(serviceKeys.map(key => [key, labels[value.services[key]]]))};
}
