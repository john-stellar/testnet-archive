# Contract event lookup indexes

Contract activity already has address-first indexes in migration 0008, and
diagnostic events have a separate contract-first index in migration 0006.
The committed-event schema (0013) originally indexed reset-first event
histories and position-first topic digests. The forward contract-event
lookup migration adds two complementary indexes:

- `archive_contract_events_address_history_idx` starts with the canonical
  32-byte contract ID, followed by descending reset date, ledger sequence,
  and event row ID. This supports contract histories across resets as well as
  reset-specific ranges. Events without a contract ID are excluded.
- `archive_contract_event_topics_any_position_idx` starts with the SHA-256
  digest of exact SCVal XDR and includes event ID and topic position.
  This supports candidate lookup at any position, without imposing uniqueness
  or putting arbitrarily large topic bytes into a B-tree key.

For example, using PostgreSQL parameters:

```sql
SELECT id, reset_date, ledger_sequence
FROM archive_contract_events
WHERE contract_id = $1
ORDER BY reset_date DESC, ledger_sequence DESC, id DESC;

SELECT event_id, topic_index
FROM archive_contract_event_topics
WHERE sha256(topic_xdr) = sha256($1::bytea)
  AND topic_xdr = $1::bytea
ORDER BY event_id, topic_index;
```

Always recheck the exact XDR bytes after a digest match. Join topics to
`archive_contract_events` by event ID and apply contract and reset predicates
when those filters are supplied. A repeated topic at another position is a
separate occurrence, not a duplicate. Ledger sequence alone is not a global
identity; the row ID is a deterministic tie-breaker, not execution order.

The original indexes remain for reset-first and position-first lookups.
The migration builds indexes over existing rows without altering the
checksums of applied migrations or rewriting event payloads. It runs in the
existing transactional migration runner: on large populated tables, schedule
the index build during a maintenance window because ordinary CREATE INDEX
blocks writes to the indexed tables. No diagnostic topics or unimported
historical data are fabricated.
