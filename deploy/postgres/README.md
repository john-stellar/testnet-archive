# Local development and testing databases

Run the local-only PostgreSQL 17 Compose configuration from the repository root
with Docker Engine and Docker Compose v2. It creates two separate PostgreSQL
clusters, not two schemas in a shared server.

| Environment | Host | Port | Database | Login | Storage |
| --- | --- | --- | --- | --- | --- |
| Development | 127.0.0.1 | 55432 | archive_development | archive_developer | Named development volume |
| Testing | 127.0.0.1 | 55433 | archive_testing | archive_tester | Disposable container tmpfs |

Set both environment variables to different local-only passwords in your shell
or supply them through your local environment manager. Compose requires both
variables even when starting only one service. Do not use production credentials,
commit passwords, or copy production data into either cluster. The example below
uses Bash to avoid placing passwords in shell history:

```sh
read -rs -p 'Local development password: ' ARCHIVE_DEVELOPMENT_DB_PASSWORD; echo
read -rs -p 'Disposable testing password: ' ARCHIVE_TESTING_DB_PASSWORD; echo
export ARCHIVE_DEVELOPMENT_DB_PASSWORD ARCHIVE_TESTING_DB_PASSWORD
docker compose -f deploy/postgres/compose.yml up -d --wait
```

Use `ARCHIVE_DEVELOPMENT_DB_PORT` and `ARCHIVE_TESTING_DB_PORT` to override
the two distinct host ports if needed. Both endpoints bind only to IPv4 loopback.
Connect a local client with the matching host, port, database, user, and password
from the table and environment. For example, to open a testing SQL session:

```sh
docker compose -f deploy/postgres/compose.yml exec testing-db psql -U archive_tester -d archive_testing
```

For application or migration tests, explicitly supply only the testing endpoint
and credentials. The local configuration does not set a global database URL or
redirect existing SQLite catalogs. Development and testing use separate Docker
networks, servers, login roles, and storage. The bootstrap users are superusers
of their own disposable/local clusters; this setup is not a production access
policy and does not protect against a privileged Docker host operator.

Stop and remove the containers while preserving development data:

```sh
docker compose -f deploy/postgres/compose.yml down
```

Testing data is lost when the testing container stops, including on restart.
Recreate it before a fresh test run and apply the migrations under test to the
testing endpoint only. The development volume survives ordinary Compose
shutdowns. Changing the development password variable after initialization does
not rotate the existing database role; rotate it explicitly using PostgreSQL.
Only use `down -v` when you intend to delete the development database too.

The database-environments workflow starts both clusters with disposable CI-only
credentials, checks their identities and separate roles, verifies that writes
do not cross between them, and checks persistence versus disposal after a stop
and restart. It uses a separate CI project and removes its volumes afterward.
No hosted or production database is provisioned or accessed by this setup.
