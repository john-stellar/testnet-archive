# PostgreSQL connection pooling

Install the optional dependencies with
`python -m pip install -r requirements-pool.txt`. The existing SQLite tools
do not require them. PostgreSQL services should create one pool per worker
process and database identity after forking, wait for its minimum connections
at startup, borrow one connection per short unit of work, and close the pool
at graceful shutdown. Do not create a pool per request or share a connection
between concurrent requests.

```python
import os
from database_pool import open_database_pool

with open_database_pool(os.environ["TESTNET_ARCHIVE_STORAGE_CATALOG_DSN"]) as pool:
    with pool.connection() as connection:
        result = connection.execute("SELECT 1").fetchone()
    # Keep the pool alive for the lifetime of the service.
```

The context manager returns connections on success or error, committing or
rolling back the transaction, and checks their health before handing them
out. A bounded waiting queue and timeout prevent indefinite buildup; handle
pool exhaustion as temporary unavailability, not as successful work. Avoid
holding a connection during S3 reads or writes. Avoid persistent session
state (including temporary tables and session-level SET); use transaction-local
settings instead. The pool does not retry application transactions.

Configure these non-secret environment settings per process:

| Variable (prefix TESTNET_ARCHIVE_DB_POOL_) | Default | Allowed |
| --- | ---: | --- |
| MIN_SIZE | 1 | 1–64 |
| MAX_SIZE | 4 | 1–64 |
| TIMEOUT_SECONDS | 5 | 1–60 |
| MAX_WAITING | 16 | 1–1024 |
| MAX_IDLE_SECONDS | 300 | 1–3600 |
| MAX_LIFETIME_SECONDS | 1800 | 1–86400 |

The minimum may not exceed the maximum. The total database connection budget
is the sum of maximum sizes across processes, replicas, and database
identities, plus direct migration, monitoring, and administrative sessions.
Leave reserved server capacity; for example, four processes with the default
maximum can use up to 16 pooled connections. Monitor pool statistics and
timeouts before increasing limits. Store connection strings in the private
runtime environment and require verified TLS for remote databases. Never
log the DSN or expose it in a command-line argument.

## Public query deadlines

The non-secret environment setting `TESTNET_ARCHIVE_DB_QUERY_TIMEOUT_MS`
defaults to 5000 milliseconds and accepts integers from 1 through 60000.
Public PostgreSQL direct sessions and pooled connections enforce PostgreSQL's
server-side statement timeout; the pool restores the limit on return. This
is separate from connection establishment and pool checkout timeouts.
Public SQLite catalog reads use a monotonic snapshot deadline and a bounded
busy timeout. A cancelled statement or interrupted SQLite read is a database
failure, not evidence of absent archive records. Public handlers return
temporary unavailability rather than successful partial results.

PostgreSQL timeouts apply per statement, and SQLite progress callbacks bound
VM execution, not all request processing or operating-system I/O. Direct
migration, ingestion, and storage catalog connections using `connect_utc`
retain their existing behavior.

## Timestamp convention

Store wall-clock instants in PostgreSQL as `TIMESTAMPTZ` and pass offset-aware
datetime values; never assume an unqualified local time is UTC. The pool sets
the session time zone to UTC when creating and returning connections.
Direct migration, ingestion, and storage catalog commands use `connect_utc`
for the same behavior, even if libpq or the server defaults to another zone.
Use this helper for new direct connections. PostgreSQL stores the instant
independently of its presentation zone; existing checksummed migrations need
no rewrite. Keep reset identities as calendar dates and Stellar ledger close
times as exact unsigned Unix seconds, including values beyond the database
timestamp range. SQLite and JSON timestamps retain their existing explicit
UTC conventions.

Private SQLite tools retain their existing behavior; this module provides the
connection lifecycle for PostgreSQL consumers and public SQLite read limits. It does not
provision a hosted database or automatically migrate SQLite. CI starts an
isolated PostgreSQL 16 service with test-only credentials and exercises
reuse, exhaustion, rollback, recovery from a terminated connection, and
shutdown. Ordinary archive CI also exercises configuration validation.
