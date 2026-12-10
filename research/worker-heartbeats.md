# Import worker registration and heartbeat tracking

The active import worker uses the persistent SQLite job database. Each
invocation registers a fresh random worker ID before claiming work, including
when no job is queued. A continuous worker keeps one registration across
all jobs and idle polling until its process exits. In parallel mode the
registration represents the coordinator process, not transient job threads;
all active jobs share its heartbeat and checkpoint shutdown signal. The registration stores its UTC Unix-second start
time, most recent heartbeat, configured interval, and optional stop time.
Registration initializes the empty queue database if necessary; existing
jobs are preserved. No machine identity, credentials, object keys, or
environment variables are collected.

The worker renews its heartbeat on a separate thread and connection every
10 seconds by default (`--heartbeat-seconds`, 1–300). This continues during
slow object downloads, verification, and idle polling. On orderly shutdown, the heartbeat
thread is joined and the registration is marked stopped. A hard process kill
leaves the last committed heartbeat for later inspection. Heartbeat failures request shutdown at the next whole-object checkpoint
(or idle polling boundary), then surface as a supervisor-visible failure.
They do not classify a successfully processed object as failed. The optional
loopback HTTP liveness endpoint remains independent of this durable registry
and closes as the worker exits.

Inspect the same database from the trusted operator host:

```sh
python tools/worker/worker_registry.py --database /path/to/jobs.sqlite
```

The read-only command returns up to 100 recent registrations (use `--limit`
for up to 1,000) and never initializes a missing database. Status is derived
at read time: stopped when a stop time exists, stale when three heartbeat
intervals have elapsed without renewal, and online otherwise. Stale is an
observation, not proof of death; database contention, suspension, and system
clock changes can affect it. Heartbeats are nondecreasing per registration.
A new process always has a new ID, and a stopped registration cannot be
renewed. Records are retained for operator inspection; there is no automatic
pruning.

The registry does not authorize job ownership, fence writes, or permit a
second worker to acquire an existing job. The existing exclusive coordinator queue lock,
per-job claim token and lease expiry, and whole-object checkpoint rules remain
authoritative. Process heartbeats do not extend or recover job leases. This change does
not migrate the runtime SQLite queue to the hosted PostgreSQL schema, start
a service, or expose worker details through the public API. The existing
Archive integrity CI matrix discovers worker registry tests, including
legacy queue compatibility, crash/stale observation, concurrent identities,
background renewal, error propagation, parallel coordinator identity, and
orderly shutdown.
