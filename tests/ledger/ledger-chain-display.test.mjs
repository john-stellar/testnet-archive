import test from "node:test";
import assert from "node:assert/strict";
import {ledgerChainDetails} from "../../web/ledger/ledger-chain-display.mjs";

const reset = "2025-06-18", other = "2025-08-14";
const previous = "ab".repeat(32), current = "cd".repeat(32), wrong = "ef".repeat(32);
const observation = {previousLedgerHash: previous, ledgerHash: current};
const batch = (date, ...ledgers) => ({reset_date: date, ledgers});
const before = {sequence: 2, ledger_hash: previous.toUpperCase()};
const after = {sequence: 4, previous_ledger_hash: current};
const rows = (indexes, sequence = 3, record = observation) =>
  Object.fromEntries(ledgerChainDetails(indexes, reset, sequence, record));

test("compares consecutive hashes within and across same-reset batches", () => {
  for (const indexes of [[batch(reset, before, {sequence: 3}, after)],
    [batch(reset, after), batch(reset, before)]]) {
    const details = rows([...indexes, batch(other, {sequence: 2, ledger_hash: wrong})]);
    assert.match(details["Previous-ledger chain link"], /^Match/);
    assert.match(details["Next-ledger chain link"], /^Match/);
    assert.match(details["Chain verification basis"], /not independently verified/);
  }
});

test("distinguishes gaps, boundaries, and unavailable hashes", () => {
  const details = rows([batch(other, before), batch(reset, {sequence: 4})]);
  assert.match(details["Previous-ledger chain link"], /adjacent ledger missing/);
  assert.match(details["Next-ledger chain link"], /hashes unavailable/);
  assert.match(rows([batch(reset, before)], 3, {})["Previous-ledger chain link"], /hashes unavailable/);
  assert.match(rows([], 2)["Previous-ledger chain link"], /^Not applicable/);
  assert.match(rows([], 4294967295)["Next-ledger chain link"], /^Not applicable/);
});

test("does not silently prefer matching observations over conflicts or missing evidence", () => {
  const mismatch = batch(reset, {...before, ledger_hash: wrong});
  assert.match(rows([mismatch])["Previous-ledger chain link"], /^Mismatch/);
  assert.match(rows([mismatch, batch(reset, before)])["Previous-ledger chain link"], /^Conflicting.*1 of 2/);
  assert.match(rows([batch(reset, before), batch(reset, {sequence: 2})])["Previous-ledger chain link"], /^Partial match/);
  assert.match(rows([batch(reset, before), batch(reset, before)])["Previous-ledger chain link"], /^Match — 2/);
  assert.match(rows([batch(reset, after)], 3, {...observation, ledgerHash: wrong})["Next-ledger chain link"], /^Mismatch/);
});
