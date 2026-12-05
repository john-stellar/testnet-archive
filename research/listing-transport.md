# Public listing transport behavior

The shared inventory client follows opaque S3 continuation tokens sequentially
for reset prefixes and object listings. A failed page is retried with the
same token; repeated tokens or duplicate identities abort the scan. A
successful inventory is only returned after all pages have been received.

Requests use a 60-second socket timeout (connection and read inactivity,
not a whole-inventory deadline). The default is three attempts per request;
the existing attempts option permits one through eight attempts. Transient
HTTP errors (408, 429, 500, 502, 503, and 504), transport interruptions,
and incomplete response bodies are retried with exponential jittered backoff.
Permanent HTTP errors, TLS errors, invalid listing metadata, and invalid XML
fail visibly. A response with a declared Content-Length must match it;
partial or encoded listing responses are rejected.

The client respects Retry-After in both seconds and HTTP-date form. If a
server requests a delay exceeding the 60-second retry-delay budget, the
request fails instead of retrying before that time. The caller may resume a
new scan later. The existing discovery snapshot and database transactions
only advance after a complete successful inventory. No incomplete scan
should be interpreted as proof that source objects disappeared.

The existing offline Python CI matrix exercises page-token preservation,
timeouts, rate limits, retries, exhausted attempts, and short responses.
