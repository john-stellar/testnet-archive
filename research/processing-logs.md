# Structured import processing logs

The queued import worker emits newline-delimited JSON to stderr in both
one-shot and continuous mode. Existing stdout job summaries remain unchanged.
On a systemd host, inspect the worker journal with:

    journalctl --user -u testnet-archive-worker.service -o cat

Each processing event uses schema `testnet-archive.processing.v1` and includes
a UTC timestamp, severity, event name, job ID, inventory scan ID, claim-attempt
ID (not the lease token), last observed state, completed-object cursor
(`next_object`), and total object count. Events from parallel jobs may
interleave; correlate by job and attempt ID.

- `job_claimed`: a worker begins an acquired claim at its existing cursor.
- `object_started`: an object attempt is about to run after the in-flight
  marker is committed; includes its zero-based ordinal, retry flag, and
  available reset date, ledger bounds, and listed compressed size.
- `object_checkpointed`: processing returned successfully and the queue
  committed its next cursor; includes the attempt duration in milliseconds.
- `object_failed`: the processor raised an exception; includes a fixed error
  category and duration, but does not assert the terminal state was committed.
- `job_finished`: a committed boundary ended the claim, including completion,
  failure, pause, cancellation, or shutdown requeue; includes claim duration.
- `job_interrupted`: an exception escaped processing or checkpointing;
  the logged cursor is last observed, not proof of current queue ownership.

Error categories are diagnostic only, not a retry policy. Raw object keys,
URLs, lease tokens, exception messages, stack traces, local paths, and
arbitrary object payloads are not emitted. Durations use a monotonic clock.
The queue remains authoritative: a process can die before a corresponding
log reaches the journal, and interrupted claims may later resume. Operators
should restrict journal access and configure retention through their existing
logging infrastructure; no new database or public API is introduced.

The Archive integrity CI matrix discovers the processing-log regression
tests automatically.
