# Public content security policies

The Vercel static deployment sends an enforcing Content-Security-Policy
response header. The identical root and web configurations support projects
configured with the repository root or the static web directory as their
Vercel root. No build or output-directory settings are changed.

The header denies resources by default, permits only same-origin scripts and
styles, same-origin and the fixed public Galexie S3 origin for connections,
and same-origin or data images. It forbids framing, plugins, base URLs, and
form submissions. Inline scripts, inline styles, and dynamic code evaluation
are not permitted. The existing page-specific meta policies remain in place:
browsers enforce both policies, so local tools still cannot make network
requests, hosted summaries can only read same-origin data, and downloads can
only connect to the fixed S3 origin. The header is required for frame-ancestors;
a meta policy cannot enforce that directive.

The separately deployed read-only HTTP services and permanent download
gateway send a data-only policy with no resource origins allowed, including
on errors, HEAD responses, and streamed responses. CSP does not replace
authorization, input validation, CORS, or response MIME types.

CI checks every static page's policy and both deployment configurations,
and exercises the data-service response headers over loopback HTTP. When
publishing on a different static hosting platform, configure an equivalent
HTTP response header there; the meta fallback alone cannot prevent framing.
Verify the actual response after deploying, including the homepage and a
direct HTML route, and retain the page-specific meta policies.
