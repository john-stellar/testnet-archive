# Public contract activity endpoints

The PostgreSQL-backed, read-only API exposes typed historical contract references
from `contract_ledger_activity` and `contract_transaction_activity`. These
records are indexed by the raw 32-byte contract ID, reset date, ledger sequence,
and, for transactions, the zero-based application-order position. An address is
validated as a canonical Stellar C StrKey, including its CRC-16/XMODEM checksum,
before it is decoded to the database identity.

| Route | Response |
| --- | --- |
| `GET /api/v1/contracts/{C-address}/activity/transactions` | Transaction references ordered newest reset, ledger, and position first |
| `GET /api/v1/contracts/{C-address}/activity/ledgers` | Deduplicated ledger-level references in descending reset/ledger order |

Both routes accept an optional canonical `reset=YYYY-MM-DD`, `limit=1..1000`
(default 100), and opaque `cursor`. The cursor binds to the original contract,
reset filter, and transaction-versus-ledger level. It is a keyset position, not a
snapshot or authorization token; insertions between requests can affect which
rows appear. Each response includes `schema`, `scope`, `contract`,
`activity_level`, `activity`, and `next_cursor` (null at the end). Invalid
parameters and noncanonical addresses return 400; unsupported routes return
404. GET and HEAD are allowed. Write methods return 405 and the `Allow` header.
Responses use `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

To run with an existing migrated PostgreSQL archive, install
`requirements-postgres.txt`, provide connection configuration through libpq's
runtime environment, and launch `python tools/public-contract-activity-api.py`.
The service listens on loopback port 8083 by default and requires a TLS reverse
proxy, rate limits, and appropriate database permissions before public exposure.
No credentials should be committed or placed in URL parameters.

Activity is *typed reference evidence*, including references in failed
transactions. It does not prove that a contract was deployed, invoked, changed
state, or emitted an event, and it does not establish archive completeness or
consensus authenticity. A missing row is not proof of historical absence. The
service does not make upstream requests or read local browser search indexes.
