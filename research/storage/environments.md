# Deployment storage environments

Use the environment-aware S3 factory for deployed archive storage:

```python
from tools.storage_environment import connect_storage

storage = connect_storage()
```

Set exactly one explicit environment in each deployment's server-side runtime.
Provision a separate bucket for each environment. These are illustrative,
non-secret settings:

| Setting | Production runtime | Staging runtime | Development runtime |
| --- | --- | --- | --- |
| TESTNET_ARCHIVE_STORAGE_ENVIRONMENT | production | staging | development |
| TESTNET_ARCHIVE_PRODUCTION_STORAGE_BUCKET | example-archive-production | unset | unset |
| TESTNET_ARCHIVE_STAGING_STORAGE_BUCKET | unset | example-archive-staging | unset |
| TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_BUCKET | unset | unset | example-archive-development |
| TESTNET_ARCHIVE_PRODUCTION_STORAGE_ENDPOINT | provider HTTPS endpoint or unset | unset | unset |
| TESTNET_ARCHIVE_STAGING_STORAGE_ENDPOINT | unset | provider HTTPS endpoint or unset | unset |
| TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_ENDPOINT | unset | unset | provider HTTPS endpoint or unset |

Each environment also accepts its own `_STORAGE_REGION` (default
`us-east-1`) and `_STORAGE_ADDRESSING_STYLE` (default `path`; other
supported values are `auto` and `virtual`). For example, the development
region variable is `TESTNET_ARCHIVE_DEVELOPMENT_STORAGE_REGION`.
Unselected settings are ignored. Missing or invalid environment and bucket
settings fail closed. Bucket names must end in the selected environment's
suffix; the factory fixes the object prefix to `production/`, `staging/`, or
`development/`. Relative reset-qualified object keys remain unchanged.

Provision three private buckets and three separate runtime identities or
credential chains with access only to their own bucket and namespace. Deny
cross-environment access at the provider, including reads, writes, and listing.
Do not reuse production credentials in staging, development, or CI. Supply credentials
outside the repository via the standard SDK credential chain. Generate
separate policies for each environment's bucket and fixed namespace using
[the least-privilege credential configuration](credentials.md).
Use HTTPS endpoints supporting atomic conditional writes, as described in
[the S3 adapter notes](../s3-object-storage.md).

Name and prefix rules prevent accidental configuration overlap, not malicious
access or incorrectly granted provider permissions. This configuration does not
create buckets or grant IAM permissions. Operators must validate isolation at
the provider before live deployment. Offline tests use synthetic credentials
and stubbed requests; they never contact any bucket. Existing local
collection and public browser behavior are unchanged.
