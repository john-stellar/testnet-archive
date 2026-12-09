# Public committed contract-event endpoints

The public v1 API serves stored PostgreSQL `archive_contract_events` records
without contacting upstream sources, initiating imports, or rewriting archive
history. Only committed system and contract events appear; diagnostic
observations remain separate, and absence from the database is not proof of
absence from unimported history.

The source-inventory HTTP service enables these endpoints only when supplied
an existing PostgreSQL connection string with `--archive-dsn`. Install the
separate `requirements-postgres.txt` dependency in that deployment. Do not
place connection strings or credentials in the public `web/` directory.

| Endpoint | Meaning |
| --- | --- |
| `GET /api/v1/contract-events?reset=YYYY-MM-DD` | List imported events within one reset |
| `GET /api/v1/contract-events/{id}` | Retrieve a retained event by its database ID |

Lists default to 50 records (maximum 100), ordered by ascending retained event
ID. Use `after` from `next_after` for stable keyset pagination. Optional
filters: `ledger` (2–4294967295), `transaction` (zero-based application
position), `contract` (checksum-valid C address), `event` (original event
index), `type=system|contract`, and `stream=transaction|ledger|all`.
The default stream is `transaction`; request `all` for ledger-level events.
Filtering on a transaction index never matches ledger-level events.

An event contains its reset, ledger, original transaction position (or null for
ledger-level events), stream, original event index, type, optional emitting
contract, original event XDR in hex, and ordered topic indexes with original
SCVal XDR in hex. Event ID is a database pagination/lookup key, not a portable
identity across reconstructed archives. Permanent references should use
reset-qualified ledger and transaction coordinates instead.

Only GET and HEAD are supported. Invalid or repeated filters return 400,
unknown event IDs and routes return 404, and missing/unavailable PostgreSQL
returns 503. The API uses repeatable-read, read-only PostgreSQL transactions
to keep each page consistent with its topics, and `Cache-Control: no-store`.
The response is evidence of retained imported records, not independently
verified consensus authenticity. No query invokes downloads or upstream scans.
