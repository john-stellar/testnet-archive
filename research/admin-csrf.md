# Cross-site request forgery protection

The public explorer is static and anonymous. Its local file tools do not submit server-side mutations. The administrative WSGI application must enforce CSRF protection before any unsafe handler (including login, logout, configuration, and import actions) can read the body or change state.

The existing `admin_auth.protect_admin` boundary automatically applies the guard after verifying the bearer credential. Its `create_app` factory reads the trusted origin from runtime configuration. The existing `admin_sessions.protect_sessions` wrapper automatically mounts the same guard without the bearer exemption, including around login and logout. For any additional dedicated cookie/session application, use:

```python
from csrf import protect_csrf

application = protect_csrf(administrative_routes, trusted_origin)
```

Set the trusted origin from protected deployment configuration (`ARCHIVE_ADMIN_ORIGIN`), not from the incoming Host, Origin, or forwarded headers. The value is the exact canonical HTTPS origin, for example `https://admin.example.test` (no path, trailing slash, or default port). With no configured origin the guard denies browser/session mutations. A malformed configured origin prevents startup.

GET and HEAD are reserved for read-only handlers; never perform a mutation via these methods, even with a query parameter. Every other browser/session request must arrive over trusted HTTPS, have an exact matching Origin header, and carry `X-CSRF-Protection: 1`. If a Sec-Fetch-Site header is present, it must be same-origin. Reject missing, null, foreign, ambiguous, or malformed origins, including sibling subdomains. Do not enable cross-origin credentialed CORS or allow arbitrary origins to read or invoke administrative handlers. The custom header is intentionally not secret: ordinary cross-origin forms cannot set it and cross-origin script requests require a preflight. The guard rejects before dispatch and returns non-cacheable HTTP 403.

For a same-origin browser client, use a relative administrative URL, explicit credentials, and the custom header on each unsafe request. For example:

```js
await fetch("/admin/action", {
  method: "POST",
  credentials: "same-origin",
  headers: {"Content-Type": "application/json", "X-CSRF-Protection": "1"},
  body: JSON.stringify(payload)
});
```

This example is a future handler contract, not an assertion that the route exists. Continue to enforce authentication and the administrator allowlist separately. CSRF protection is not authorization, and cannot protect against same-origin script injection. Session cookies should additionally be Secure, HttpOnly, and SameSite, as applicable.

An API that uses explicit, per-request bearer credentials may opt into `allow_verified_bearer=True` only after a trusted authentication layer validates the Authorization header and replaces `REMOTE_USER` and `AUTH_TYPE`. The exemption applies only to a verified bearer request without browser Origin, Cookie, Referer, or Sec-Fetch-Site headers. Cookie-based or browser requests still require the guard. Never enable the exemption before authentication or trust identity headers from the client.

The Python unittest CI matrix exercises the middleware with synthetic credentials, malicious origins, absent configuration, unsafe methods, and a handler call counter to verify that rejected requests cannot execute a mutation.
