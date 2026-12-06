-- Support address-first histories across resets and exact topics at any position.
-- Retain the original reset-first and position-first indexes for scoped queries.
CREATE INDEX archive_contract_events_address_history_idx
    ON archive_contract_events (contract_id, reset_date DESC, ledger_sequence DESC, id DESC)
    WHERE contract_id IS NOT NULL;

-- A digest is a bounded candidate key, not proof of equality. Always recheck
-- topic_xdr against the original bytes. No uniqueness constraint: repeated
-- topics in different positions or events are valid.
CREATE INDEX archive_contract_event_topics_any_position_idx
    ON archive_contract_event_topics (sha256(topic_xdr), event_id, topic_index);
