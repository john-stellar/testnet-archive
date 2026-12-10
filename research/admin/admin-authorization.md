# Administrative account authorization

The public archive explorer remains static and anonymous. The separate
administrator API factory `tools/admin/admin_auth.py:create_app()` enforces both
server-side authentication and the explicit account authorization boundary in
`tools/authorization.py`.

The factory wraps the entire dedicated administrative WSGI application, including
read-only administrative endpoints and every HTTP method, before routing. Its
authentication layer runs outside this wrapper and sets WSGI `REMOTE_USER` only
after verifying the account's identity. The authorization step in server
composition is:

```python
import os
from tools.authorization import require_administrator

protected_admin = require_administrator(
    admin_application, os.environ.get("ARCHIVE_ADMIN_ACCOUNTS")
)
# Mount only protected_admin behind the trusted authentication layer.
```

Configure `ARCHIVE_ADMIN_ACCOUNTS` on the server as a comma-separated list of
stable account identifiers from one trusted identity realm. Do not commit actual
account configuration or credentials. Identifiers match exactly and case-sensitively;
wildcards, roles, email domains, client headers, and mere authentication do not
grant access. Missing or empty configuration authorizes nobody. Malformed entries
abort startup. Restart or rebuild the application after changing the allowlist. The current
bearer authentication implementation has one verified principal, `administrator`;
explicitly list that identifier to authorize it. Other identifiers grant no
access until a trusted authentication provider supports them. No production
account is enabled by default.

The wrapper rejects unauthenticated and unauthorized requests with a generic
non-cacheable 403 before invoking any administrative handler. The authentication
layer may issue its own challenge before authorization. Never derive
`REMOTE_USER` from an unverified client header, query parameter, cookie, or
request body. Do not mount the unwrapped application on another route. Public
archive routes remain outside this administrative boundary. The authorization component does
not implement authentication itself; see [administrator authentication](../administrator/administrator-authentication.md)
for the current bearer authentication contract. Browser sessions and associated
CSRF protections are not implemented.

The standard Python test discovery in Archive integrity CI exercises the
boundary, including missing configuration, unknown identities, header spoofing,
and denied requests across HTTP methods.
