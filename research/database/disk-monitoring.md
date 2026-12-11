# PostgreSQL database disk consumption monitoring

Run `python tools/database/disk-monitor.py` from the repository root on a
trusted monitoring runner. The command opens one certificate-verified,
read-only PostgreSQL session and measures
`pg_database_size(current_database())` in a read-only transaction with a
five-second statement timeout. It does not scan application tables, modify
data, or print connection strings and driver diagnostics.

## Configure the monitoring identity

Provision a dedicated login for monitoring. Grant it database connection
access only; it does not need application schema or table privileges. If the
role setup has revoked `CONNECT` from `PUBLIC`, grant it explicitly:

```sql
CREATE ROLE archive_disk_monitor_login LOGIN;
GRANT CONNECT ON DATABASE archive TO archive_disk_monitor_login;
```

Use a private libpq connection string with an explicit remote host, database,
user, and `sslmode=verify-full`. Configure the provider CA through the normal
libpq trust configuration. Store the DSN in the trusted runner's secret
manager, never in source control or a command-line argument.

Set these environment variables:

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `TESTNET_ARCHIVE_DB_DISK_MONITOR_DSN` | Yes | — | Private remote PostgreSQL DSN with verified TLS |
| `TESTNET_ARCHIVE_DB_DISK_LIMIT_BYTES` | Yes | — | Operator-defined database allocation budget in bytes |
| `TESTNET_ARCHIVE_DB_DISK_WARNING_PERCENT` | No | `80` | Warning threshold from 1 through 99 percent |

For example, export the values from the trusted secret manager and run the
command without placing credentials in shell history:

```sh
python tools/database/disk-monitor.py
```

The JSON report includes the observation time, database name, allocated bytes,
configured limit, remaining bytes, usage percentage, and any alert. Exit status
0 means below the warning threshold, 1 means a warning or critical capacity
alert, and 2 means the assessment could not be completed or its configuration
was invalid. Failures expose only the exception class; inspect protected
operator-side diagnostics without publishing connection details.

## Scheduled monitoring

The `PostgreSQL database disk monitoring` GitHub Actions workflow runs hourly
and on manual dispatch. Configure the repository Actions secret
`TESTNET_ARCHIVE_DB_DISK_MONITOR_DSN` and variable
`TESTNET_ARCHIVE_DB_DISK_LIMIT_BYTES`; optionally set
`TESTNET_ARCHIVE_DB_DISK_WARNING_PERCENT`. When the DSN or limit is absent,
the workflow records an explicit unconfigured observation and does not contact
a database. Configured runs retain sanitized JSON measurements for 90 days.
Enable workflow-failure notifications for operators: capacity alerts and
connection or query failures make the monitoring job fail. Pull requests and
pushes run the offline regression tests without using production credentials.

## Measurement scope

`pg_database_size(current_database())` measures the bytes occupied by files
belonging to the connected database, including its tables, indexes, and TOAST
relations across tablespaces. The configured limit is an operator-defined
budget for that database, not a value discovered from the provider. The
measurement does not include WAL, other databases in the cluster, backups,
snapshots, or free capacity on the host or provider volume. Monitor those
separately with provider or host-level metrics and alerts; do not interpret
this report as a complete filesystem-capacity measurement.

The sample is a point-in-time observation, not a growth forecast or automatic
quota enforcement. The monitor never deletes data, changes database settings,
or attempts remediation. Keep the database backup destination's free space
and backup freshness under separate monitoring.
