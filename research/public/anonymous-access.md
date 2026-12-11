# Anonymous public access checks

The archive's public explorer and documented public reads do not require
an account, session cookie, or API key. The browser regression workflow opens
a fresh Chromium context with page-level cookie reads and writes denied,
service workers blocked, and a request guard that rejects external requests
and cookie, authorization, and API-key headers. It loads the public catalog,
searches a synthetic local index, and creates a historical download reference.
The context must remain cookie-free throughout the workflow. This tests the
application without cookie access; it is not a claim about all browser privacy
settings or third-party websites.

The Python regression suite independently exercises discovery, inventory,
reset listing, coverage, and full, HEAD, and range artifact downloads through
real loopback HTTP handlers with synthetic catalogs. Each call uses a fresh
connection and no session or authentication headers (only the Range header
for the partial download). It checks successful contents and rejects
authentication challenges or session-cookie issuance, including an invalid
public query. The published OpenAPI document must advertise no security
requirements for public GET and HEAD operations.

The public interface smoke workflow uses a credential-free HTTPS client
without a cookie jar or automatic redirects to verify the deployed static
site, catalog, and API specification. The public API is deployed separately;
local fixture coverage is not verification of an operator's deployed ingress.
The checks do not alter administrator access controls or guarantee that
any particular historical export is available at its original source.
