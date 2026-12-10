# Import selection coverage

The protected import dashboard distinguishes three mutually exclusive range
states within each reset's observed selection bounds: already imported,
available upstream but not imported, and unavailable (neither imported nor
listed). Text headings and solid/dashed colored cell borders convey the
distinction; the text does not depend on color. The source intervals are
coalesced from exact object bounds in the same completed inventory scan as
the range selector, not from its outer bounds alone.

Set `TESTNET_ARCHIVE_IMPORTED_COVERAGE_SNAPSHOT` in the administrator service
to the trusted local JSON snapshot produced by
`python tools/publish/publish-coverage.py ARCHIVE`. Publish updates atomically. The
snapshot represents byte- and sequence-checked saved archive coverage, not a
live query or consensus proof. With a missing, unreadable, or invalid snapshot,
the imported state is unknown, and listed/unlisted ranges are shown without
claiming that they are available or unavailable for import. A valid empty
snapshot means no imported ranges were recorded.

Imported intervals outside the selectable source bounds and the unknown
terminal tail are not classified. A source listing is not proof of successful
retrieval. The status view is read-only; it does not prevent draft selection,
download objects, or submit jobs.
