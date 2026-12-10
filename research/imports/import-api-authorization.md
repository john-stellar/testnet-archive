# Import API authorization

Register all import-related HTTP handlers as one WSGI application through
`admin_auth.create_app(import_application=...)`. The factory routes the exact
`/admin/imports` namespace and its descendants only after HTTPS, bearer
authentication, and explicit administrator-account authorization. This applies
to all methods, including read-only job status and future import actions, before
the import application sees the request or performs any work.

The import application receives the original path, method, and verified
`REMOTE_USER`, but not the raw bearer credential. Missing or invalid credentials
return 401; authenticated but unlisted accounts return 403. All responses are
non-cacheable. The public source-inventory API remains separate and read-only.
Do not mount import handlers directly, or alias them through the public API.

No actual HTTP import job handlers exist yet; without an import application the
factory returns 404 for authorized import requests. Existing operator-only CLI
collection commands remain unchanged. Future import job implementations must use
this boundary and add endpoint-specific tests. See
[administrator authentication](../administrator/administrator-authentication.md) and
[account authorization](../admin/admin-authorization.md) for deployment configuration.

Unsafe browser import requests also pass the [CSRF guard](../admin/admin-csrf.md) before dispatch. Reserve GET and HEAD for read-only operations; use the configured `ARCHIVE_ADMIN_ORIGIN` and `X-CSRF-Protection: 1` for browser mutations.
