# Public artifact delivery origin

This optional Nginx configuration offloads large compressed downloads from the
application to a dedicated, read-only anonymous publication origin. The existing
verified API and permanent redirect gateway retain their current behavior.

Use only a separate release filesystem at `/srv/testnet-archive/public-releases`
(or change the root explicitly). The publisher must independently verify the
size and SHA-256 of each release, stage outside the served root, and publish
atomically without overwriting an existing immutable identity. Every artifact
in this root must be approved for anonymous distribution; the static server
does not consult the catalog or verify each file. Never mount ingestion
storage, staging directories, or credentials here. Give the origin read-only
access, and keep publisher credentials and private storage separate.

Install Nginx, provision `/run/testnet-archive-origin` for its PID and the
usual Nginx runtime/temp directories for the service account, and validate
the config with `nginx -t -c /absolute/path/to/nginx.conf`. Run it as a
dedicated service (foreground mode with `-g 'daemon off;'` if supervised).
The example listens on loopback port 8080. Place it behind the trusted HTTPS
ingress for the separate public release hostname and configure that hostname
as `ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN` for the permanent redirect gateway.
Configure ingress request, concurrency, bandwidth, and transfer limits
and monitor origin logs and egress before enabling anonymous downloads.

The origin streams static bytes using sendfile, supports HEAD and single
byte ranges, and disables recompression and directory listing. Full 200
and conditional 304 responses without Range have a five-minute shared
cache lifetime and must revalidate afterward; Range requests and errors
are not cacheable. The bounded lifetime allows recovery from publication
withdrawals without treating permanent redirect targets as immutable cache
entries. Configure any CDN to honor these headers, preserve exact paths,
avoid transforming the compressed bytes, and avoid caching errors or range
responses. Native Nginx ETags are HTTP validators, not independent SHA-256
evidence. Keep the independent digest and size in the trusted catalog.
Never overwrite an object at the same URL; withdraw the release and purge
its CDN cache if a problem is discovered. Browser caches may retain a
previous response until the five-minute lifetime expires.

Before publishing a catalog entry, confirm GET returns the exact expected
bytes and length, HEAD returns metadata without a body, a valid Range
returns 206, and the SHA-256 matches the independent pin. Exercise the
reference configuration with `python tests/public/test_public_origin.py -v`
on a machine with Nginx installed. The Archive integrity workflow also runs
these tests against a synthetic release, not production objects.

This is deployment configuration, not a live infrastructure change.
