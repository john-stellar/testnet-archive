# Administrator sessions

The public static explorer remains anonymous. The separate administrator WSGI service can exchange fresh administrator authentication for an opaque session via `tools/admin/admin_sessions.py`. Mount this wrapper around the entire dedicated administrator application, not around individual privileged routes.

Once the administrator authentication and authorization components are installed, compose the application on the server:

```python
import os
from functools import partial
from tools.admin_auth import protect_admin, DIGEST_ENV, _admin_routes
from tools.authorization import require_administrator
from tools.admin_sessions import protect_sessions

application = protect_sessions(
    _admin_routes,
    partial(protect_admin, token_sha256=os.environ[DIGEST_ENV],
            trusted_origin=os.environ["ARCHIVE_ADMIN_ORIGIN"]),
    partial(require_administrator,
            configured_accounts=os.environ.get("ARCHIVE_ADMIN_ACCOUNTS")),
    origin=os.environ["ARCHIVE_ADMIN_ORIGIN"],
)
```

Use the actual internal administrator router in place of the example router when adding routes. Expose only the composed application. Do not mount the bearer-only or unprotected router alongside it. The wrappers must authenticate fresh credentials and authorize the verified identity, not trust client-provided identity headers.

Configure the exact dedicated HTTPS origin (scheme, host, and nondefault port if applicable; no trailing slash). The trusted reverse proxy must set the WSGI scheme correctly, reject unexpected hosts, strip untrusted forwarding headers, disable caching, apply rate and request-size limits, and never log Authorization, Cookie, or Set-Cookie headers. Keep all administrative state changes on unsafe HTTP methods; GET and HEAD must be read-only. All other methods pass through the [CSRF guard](admin-csrf.md). Do not enable cross-origin credentialed access or serve untrusted content on the administrator origin.

- POST /admin/session/login with fresh administrator authentication, the configured Origin, and `X-CSRF-Protection: 1` returns 204 and a new host-only Secure, HttpOnly, SameSite=Strict cookie. Any supplied prior valid session token is revoked after successful authentication and authorization.
- Subsequent administrative requests use the cookie; unsafe methods must also carry the exact configured Origin and `X-CSRF-Protection: 1`. Every request is checked against current authorization before dispatch. Missing, malformed, duplicate, expired, or revoked session cookies return 401. Raw cookies and bearer headers are not passed to the protected router.
- POST /admin/session/logout with the configured Origin and `X-CSRF-Protection: 1` revokes the server-side token and clears the cookie, including when no valid session remains. Login and logout reject query strings and non-POST methods.
- The default absolute lifetime is eight hours and idle lifetime is 30 minutes. Activity never extends the absolute deadline. Tokens use 256 random bits; only SHA-256 digests are retained in a bounded, thread-safe in-memory store. At capacity, new sessions fail with 503 rather than evicting other active sessions. Expired records are removed on subsequent store activity.

Use a single WSGI worker process (threads are supported). Restarting it invalidates every session; restart when rotating credentials or changing account configuration. This implementation intentionally does not share sessions between workers, persist tokens, or provision the production service. Use a shared revocable store before scaling across processes or hosts. No production credentials or session data belong in Git.

The existing Python unittest discovery in Archive integrity CI covers session authentication and authorization, expiration, rotation, revocation, cookie attributes, CSRF, HTTPS, and bounded storage using synthetic identities and a controllable clock.
