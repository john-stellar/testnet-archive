# Data lake discovery service

The Python module `tools/datalake_discovery.py` is the backend boundary for
anonymous public Galexie listings. From the repository root, with `tools` on
the Python import path, a server or worker can call:

```python
from datalake_discovery import list_resets, inventory, discover_gaps, estimate, discover

resets = list_resets()
report = inventory("2025-06-18")
gaps = discover_gaps("2025-06-18")
storage = estimate()
changes = discover()  # Pass changes["snapshot"] on the next complete scan.
```

- `list_page` returns one page; `iter_entries` streams pages and must be fully
  consumed before publication. `all_entries` and the report functions return
  only after their complete scan succeeds.
- The default transport uses the existing fixed public bucket, bounded XML
  reads, no redirects, retry policy, and strict object-key validation. Tests
  or backend callers can inject a transport with `opener`, or inject a
  `page_loader` into the pagination and gap helpers; `estimate` accepts a
  page reader, and `discover` accepts an inventory loader.
- Calls return data, not console output. By default they do not persist state, download
  ledger payloads, claim complete reset coverage, or verify consensus. An explicitly
  injected sample reader may measure verified samples for storage estimates.
  Listing errors propagate to the caller; an empty result is not an error.
- Existing `testnet_archive.py` imports and CLI commands, as well as
  `testnet-gaps.py`, `estimate-storage.py`, and `discover-batches.py`, retain
  their existing interfaces and current JSON report formats. No server framework or
  HTTP endpoint is introduced by this refactor.
