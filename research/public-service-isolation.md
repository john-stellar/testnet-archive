# Public and administrative service isolation

Run the public static explorer, read-only public API, and administrator WSGI
application as separate services. Do not import or mount the administrator
application in the public server, even behind an authentication check.

| Service | Upstream | Permitted access |
| --- | --- | --- |
| Static explorer | Dedicated static root containing only `web/` | Published assets only |
| Public API | Loopback port 8080 | Published catalog and coverage reads |
| Administrator API | Separate loopback port 8001 | Authorized administrative operations |

Use different OS identities and runtime configurations. The public process
must not receive administrator bearer digests, session or audit databases,
job queues, worker credentials, write-capable database roles, or object-storage
write credentials. Grant only read access to published catalog databases and
coverage snapshots; retain write permissions with the collector and worker
identities. Keep private state outside the static document root. The public
API opens SQLite catalogs in read-only mode and uses query-only connections.

Expose the two API services through distinct HTTPS virtual hosts or equivalent
separate ingress policies. On the public host, route only the supported public
API namespace to the public upstream and serve static assets from the dedicated
document root. Reject administrative paths without forwarding them. Strip
Authorization, Cookie, and client-supplied identity or rewrite headers on the
public upstream. On the administrator host, forward only the exact `/admin`
path and its slash-delimited descendants to the protected WSGI application;
reject other paths. Preserve the original path and enforce HTTPS using trusted
proxy configuration. Never fall back to the other upstream on a 404 or
authentication failure. Restrict direct access to both upstream listeners.

The applications also enforce their own route boundaries: the public server
does not dispatch administrative paths regardless of the supplied credential,
and the administrator factory rejects non-administrative paths before
authentication, authorization, or audit processing. Existing administrative
authentication, authorization, and CSRF protections remain in force.

The Python CI suite tests both directions against actual HTTP and WSGI entry
points, including unsafe methods, forged headers, valid synthetic bearer
credentials, and unexpected paths. This repository does not provision or
verify a production reverse proxy, host firewall, or operating-system accounts;
operators must apply the separation above and verify both ingress hosts before
exposing them.
