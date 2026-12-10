# Public service disclosure boundary

Public HTTP services share a handler and server that emit fixed diagnostic
messages and numeric response statuses, without request targets, headers,
exception text, tracebacks, or runtime version information. Protocol errors
use fixed public phrases. Existing versioned JSON error responses and successful
archive payloads retain their established contracts.

These controls complement public/admin route separation, safe API errors, and
structured worker logs. Public deployments must not expose private state,
operator journals, configuration files, or credential-bearing artifacts.
Keep privileged diagnostics in access-controlled operator infrastructure;
configure ingress logging to omit sensitive request data as well.

The Archive integrity Python matrix discovers the synthetic HTTP privacy
regression tests. No live credentials or private logs are needed.
