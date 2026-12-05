// The catalog describes manifest claims, not verified archive bytes.
export function resetCoverage(rows) {
  const groups = new Map();
  for (const {manifest} of rows) {
    if (!manifest) continue;
    const {reset_date, ledger_range: {first, last}} = manifest;
    if (!groups.has(reset_date)) groups.set(reset_date, []);
    groups.get(reset_date).push({first, last});
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b)).map(([reset_date, ranges]) => {
    const covered_ranges = [];
    for (const range of ranges.sort((a, b) => a.first - b.first || a.last - b.last)) {
      const previous = covered_ranges[covered_ranges.length - 1];
      if (previous && range.first <= previous.last + 1) {
        previous.last = Math.max(previous.last, range.last);
      } else {
        covered_ranges.push({...range});
      }
    }
    const missing_ranges = [];
    let next = 2;
    let covered_ledger_count = 0;
    for (const {first, last} of covered_ranges) {
      if (first > next) missing_ranges.push({first:next, last:first - 1});
      covered_ledger_count += last - first + 1;
      next = last + 1;
    }
    return {reset_date, manifest_count:ranges.length, covered_ranges, covered_ledger_count,
      missing_ranges, assessed_through:next - 1, tail_unknown:true};
  });
}

export function formatRanges(ranges) {
  return ranges.length ? ranges.map(({first, last}) => first === last ? String(first) : first + " – " + last).join(", ") : "None";
}
