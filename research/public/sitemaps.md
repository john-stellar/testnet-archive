# Historical record sitemaps

Generate sitemaps from the publication's authoritative manifest of already
published canonical record pages. Supply one absolute HTTPS URL per line,
sorted in ascending ASCII order without duplicates. Each URL must identify
the exact historical record and reset. Do not enumerate upstream ledger
ranges, unpublished imports, local indexes, API lists, or fragment-only
references. The current static explorer does not serve hosted record pages;
therefore this command deliberately does not advertise synthetic records.

```sh
python tools/publish/sitemaps.py \
  --origin https://archive.example \
  --urls published-record-urls.txt \
  --output sitemap-publication
```

Use the real public website origin in place of the example. The output directory
must not already exist. The generator stages all files before publishing the
directory, fails on malformed, duplicate, out-of-order, or empty input, and
rejects cross-origin and fragment URLs. It writes a root sitemap index
(`sitemap.xml`) and content-addressed XML segments. The default limits are
10,000 URLs and 10 MiB of uncompressed XML per segment, including escaping and
XML overhead. Options `--max-count` and `--max-bytes` can adjust these
limits without exceeding 50,000 URLs or 50 MiB. The index itself is also
bounded to 50,000 entries and 50 MiB; generation fails if those limits would
be exceeded rather than publishing incomplete results.

Deploy all generated files at the website root as one consistent publication,
serving XML with the appropriate content type. Add
`Sitemap: https://archive.example/sitemap.xml` to the site's robots.txt only
when the index and its children are published. Keep prior content-addressed
segments available while old sitemap indexes may still be cached. Regenerate
after publishing new record pages, not merely after discovering source ranges.
An empty archive has no historical sitemap to submit. No generated record
URLs or deployment credentials are committed.
