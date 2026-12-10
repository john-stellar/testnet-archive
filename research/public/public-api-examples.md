# Public API request examples

These examples use the [read-only HTTP API](public-reset-coverage-api.md), not
the static explorer. Start the catalog service as described there first. Its
default address is `http://127.0.0.1:8080`; no administrator token is required.
For a deployed API, set `API_BASE_URL` to its HTTPS origin (without an API path).

All three examples request the reset list and the coverage for a selected
reset. Set `RESET` to a date from the reset list, using YYYY-MM-DD. The date
below is illustrative; a reset absent from your catalog returns HTTP 404.

```sh
export API_BASE_URL=http://127.0.0.1:8080
export RESET=2026-08-14
```

## Python

Python 3 with the standard library is sufficient. Save as a Python script and run
with `python3`. HTTP errors raise an exception rather than returning a
successful result.

```python
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

base = os.environ.get("API_BASE_URL", "http://127.0.0.1:8080").rstrip("/")
reset = quote(os.environ["RESET"], safe="")

def get(path):
    request = Request(base + path, headers={"Accept": "application/json"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)

print(json.dumps(get("/api/v1/resets")))
print(json.dumps(get("/api/v1/coverage/" + reset)))
```

## JavaScript

Run with Node.js 22 or later (built-in fetch); save as an `.mjs` file.
Check the HTTP status before reading a successful result.

```javascript
const base = (process.env.API_BASE_URL ?? "http://127.0.0.1:8080").replace(/\/+$/, "");
const reset = encodeURIComponent(process.env.RESET);

async function get(path) {
  const response = await fetch(base + path, {
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}: ${await response.text()}`);
  return response.json();
}

console.log(JSON.stringify(await get("/api/v1/resets")));
console.log(JSON.stringify(await get("/api/v1/coverage/" + reset)));
```

## curl

Use a shell with curl installed. `--fail-with-body` retains an HTTP error
response body while returning a nonzero exit status (curl 7.76 or later).

```bash
set -e
BASE="${API_BASE_URL:-http://127.0.0.1:8080}"
curl --silent --show-error --fail-with-body --max-time 10 \
  -H 'Accept: application/json' "${BASE%/}/api/v1/resets"
printf '\n'
curl --silent --show-error --fail-with-body --max-time 10 \
  -H 'Accept: application/json' "${BASE%/}/api/v1/coverage/${RESET:?Set RESET to YYYY-MM-DD}"
printf '\n'
```

## Source inventory and pagination

To inspect the observed source objects for the same reset, request a bounded
page using the [source inventory API](../source/source-inventory-api.md):

```sh
curl --silent --show-error --fail-with-body --max-time 10 --get \
  --data-urlencode "reset=$RESET" --data-urlencode 'status=listed' \
  --data-urlencode 'limit=100' \
  "${API_BASE_URL%/}/api/v1/source-inventory"
```

If `next_cursor` is not null, pass its exact value as the `cursor` query
parameter (URL-encoded), keeping `reset` and `status` unchanged. Repeat
until `next_cursor` is null. An HTTP 409 means the inventory changed:
discard the partial results and restart from the first page. Do not confuse
source listing observations with imported coverage. In the coverage response,
`imported_state: "unknown"` and null imported ranges mean that imported
coverage has not been established, not that no ledgers were imported.

Other errors include 400 for invalid parameters and 503 for unavailable
catalogs. Inspect the response and correct the input or service configuration;
none of these endpoints starts an import.
