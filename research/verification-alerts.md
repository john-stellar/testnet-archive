# Failed verification monitoring

The verification monitor reads only persisted `outcome = 'failed'` rows from
`archive_verification_results`. It uses the existing read-only PostgreSQL
evidence connection, `ARCHIVE_EVIDENCE_DSN`, and selects only the observation
ID, check kind, and UTC observation time. It does not read artifact identifiers,
digests, diagnostic detail, or credentials, and it never changes database rows.

The monitor runs every five minutes with a rolling 24-hour window by default.
It retains the IDs of recent failures in a private state file and reports each
newly observed failure once. The first run reports every failure already
present in the selected window. Repeated scans retain the recent-failure counts
in JSON but do not fail again for already reported IDs. The window can be
configured from 60 seconds through 30 days. A window longer than the timer
interval gives missed or delayed runs a chance to catch up.

Exit status is 1 when a new failed observation is found, 0 when no new failure
is found, and 2 when configuration, database access, state, or query validation
fails. Configure external host alerting for failed systemd units. The JSON
report groups recent and new failures by check kind without exposing the
underlying archive object or verifier diagnostics.

This is an observation monitor, not a verifier or a result writer. It does not
run checks or insert rows. It can detect only failures that a verification
publisher has already persisted in `archive_verification_results`. An empty
result window means no failed observations were recorded in that window; it
does not prove that verification ran, that all results were persisted, or that
the archive is healthy. `unavailable` observations remain distinct and are
not counted as failed attempts.

## Deployment

Apply the versioned PostgreSQL migrations, including the partial time index in
migration 0021, with the dedicated migration identity before enabling the
monitor. See [database migration operations](database/migrations.md) and the
[PostgreSQL role model](postgres/roles.md).

Install the monitor's PostgreSQL driver into the archive virtual environment:

```sh
.venv/bin/python -m pip install -r requirements-postgres.txt
mkdir -p ~/.config/testnet-archive
chmod 700 ~/.config/testnet-archive
```

Create `~/.config/testnet-archive/verification-alerts.conf` with an
`ARCHIVE_EVIDENCE_DSN` value for a dedicated read-only database login. The
monitor reads `archive_internal.archive_verification_results` explicitly and
needs only column-level SELECT on `id`, `check_kind`, `outcome`, and
`checked_at`, plus USAGE on `archive_internal`. For example, create a
non-login capability role, then grant it to the login provisioned through the
operator's identity or secret-management system:

```sql
CREATE ROLE archive_verification_monitor NOLOGIN NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA archive_internal TO archive_verification_monitor;
GRANT SELECT (id, check_kind, outcome, checked_at)
    ON archive_internal.archive_verification_results
    TO archive_verification_monitor;
GRANT CONNECT ON DATABASE archive TO verification_monitor_login;
GRANT archive_verification_monitor TO verification_monitor_login;
```

Replace `verification_monitor_login` with the actual dedicated login role.
Do not reuse an application login with broader access. Use verified TLS for
remote connections and the operator's secret-management process. Protect the
file with mode 0600; never put a connection string in Git, a command-line
argument, or a public service environment.

The systemd unit is installed with the other user units. Enable the timer and
run one initial check:

```sh
systemctl --user daemon-reload
systemctl --user enable --now testnet-archive-verification-alerts.timer
systemctl --user start testnet-archive-verification-alerts.service
journalctl --user -u testnet-archive-verification-alerts.service -n 100
```

The monitor stores only recent numeric observation IDs and its last scan time
under the systemd user state directory, normally
`~/.local/state/testnet-archive/verification-alerts.json`. Keep that state
directory persistent and private. Deleting the state intentionally causes
failures still inside the lookback window to be reported again. The timer is
persistent, but it cannot guarantee that a scheduled run or external alert
delivery succeeds; monitor the unit and journal independently.
