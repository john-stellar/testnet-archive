import {strictManifest, validDate, validateBounds} from "./manifest.mjs";
import {resetCoverage} from "./coverage/coverage.mjs";
import {loadArchiveState} from "./archive/archive-state.mjs";

function parseSource(snapshot) {
  const stamp = snapshot?.observed_at_utc;
  if (snapshot?.schema !== "stellar-testnet-source-coverage-v1" ||
      typeof stamp !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(stamp) ||
      !validDate(stamp.slice(0, 10)) || !Number.isFinite(Date.parse(stamp)) ||
      !Array.isArray(snapshot.resets)) {
    throw new Error("Invalid source coverage snapshot.");
  }
  const dates = new Set(), rows = [];
  for (const reset of snapshot.resets) {
    if (!reset || !validDate(reset.reset_date) || dates.has(reset.reset_date) ||
        !Array.isArray(reset.ranges)) throw new Error("Invalid source reset.");
    dates.add(reset.reset_date);
    for (const range of reset.ranges) {
      if (!Array.isArray(range) || range.length !== 2) throw new Error("Invalid source range.");
      const [first, last] = range;
      validateBounds(first, last);
      rows.push({manifest: {reset_date: reset.reset_date, ledger_range: {first, last}}});
    }
  }
  const merged = new Map(resetCoverage(rows).map(row => [row.reset_date, row]));
  return {observed_at_utc: stamp, resets: [...dates].sort().map(reset_date =>
    merged.get(reset_date) || {reset_date, covered_ranges: [], missing_ranges: null, assessed_through: null})};
}

export function readSourceCoverage(text) {
  return parseSource(strictManifest(text));
}

export function showSourceCoverage(render, fetcher = fetch) {
  return loadArchiveState(new URL("./source-coverage.json", import.meta.url), {
    load: async (url, options) => {
      const response = await fetcher(url, {...options, credentials: "omit", redirect: "error", cache: "no-cache"});
      return {ok: response.ok, status: response.status,
        json: async () => strictManifest(await response.text())};
    },
    parse: parseSource, isEmpty: value => value.resets.length === 0, render
  });
}

// Both inputs are sorted, merged inclusive intervals. Never enumerate ledgers.
export function subtractRanges(available, imported) {
  const result = [];
  let i = 0;
  for (const {first, last} of available) {
    let next = first;
    while (i < imported.length && imported[i].last < next) i++;
    while (i < imported.length && imported[i].first <= last) {
      const covered = imported[i];
      if (covered.first > next) result.push({first: next, last: covered.first - 1});
      next = Math.max(next, covered.last + 1);
      if (next > last) break;
      i++;
    }
    if (next <= last) result.push({first: next, last});
  }
  return result;
}

export function compareCoverage(source, imported) {
  const known = result => ["ready", "empty"].includes(result.state);
  const upstream = new Map((known(source) ? source.value.resets : []).map(row => [row.reset_date, row]));
  const archive = new Map((known(imported) ? imported.value : []).map(row => [row.reset_date, row]));
  return [...new Set([...upstream.keys(), ...archive.keys()])].sort().map(reset_date => {
    const sourceRow = upstream.get(reset_date);
    const available = sourceRow?.covered_ranges ?? null;
    const saved = known(imported) ? archive.get(reset_date)?.covered_ranges ?? [] : null;
    return {reset_date, available, imported: saved,
      unimported: available === null || saved === null ? null : subtractRanges(available, saved),
      source_gaps: sourceRow?.missing_ranges ?? null, source_through: sourceRow?.assessed_through ?? null};
  });
}
