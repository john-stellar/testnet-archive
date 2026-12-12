# Production deployment smoke tests

The Production deployment smoke workflow listens for Vercel for GitHub's
vercel.deployment.promoted repository-dispatch event. Vercel emits this event
after a deployment is promoted to serve production traffic. The workflow
checks out the exact Git commit from client_payload.git.sha and probes the
deployed URL from client_payload.url. Vercel requires the workflow to exist
on the repository's default branch before its dispatch events can trigger a
run. See the Vercel for GitHub documentation:
https://vercel.com/docs/git/vercel-for-github

The smoke check validates the URL against the archive's permanent domain,
legacy Vercel alias, and project-specific Vercel deployment hostnames before
making requests. It checks the homepage, application module, manifest module,
stylesheet, archive catalog schema, and OpenAPI title. Each response must
return HTTP 200, the expected media type, no session cookie, and the expected
content, within a 10-second timeout and a 1 MiB response limit. Redirects are
not followed, and every asset is checked even if another fails. Requests use
no cookies, API keys, storage access, or administrator endpoints.

A manual run is available through the workflow's workflow_dispatch input.
Supply only an approved production origin; the same host validation applies.
The check verifies the deployed static interface and published API
specification, not the separately deployed API backend or archive data.

For the CI and production acceptance gate, including checks against both
public aliases and evidence requirements, see the
[CI and production smoke acceptance guide](production-acceptance.md).
