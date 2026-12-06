# Exact monetary values

Canonical XDR is the authority for archival amounts, fees, balances, price
numerators and denominators, and contract values. Do not replace the original
XDR with a decimal approximation or a reconstructed transaction.

- Classic monetary fields are signed 64-bit integers in units of 10^-7 of the
  asset (stroops for XLM). Preserve the integer, including zero and signed
  historical deltas. Format classic amounts with integer division at seven
  decimal places, never binary floating point.
- The outer fee-bump bid and the charged fee are signed 64-bit XDR fields;
  ordinary envelope fee bids are unsigned 32-bit fields. Keep them separate
  even when they happen to be equal.
- Soroban token amounts may be signed 128-bit integers. Preserve the complete
  integer and do not assume every contract token uses seven decimals. Only
  interpret a contract value as monetary when its semantics are known.
- At a JSON boundary, encode monetary base units as decimal strings, because
  JavaScript numbers cannot distinguish all adjacent 64- or 128-bit integers.
  Keep rational prices as their exact numerator and denominator rather than
  converting them to a floating-point ratio.
- For future derived database columns, use exact integers or unscaled PostgreSQL
  NUMERIC with explicit integral-value and range checks (not FLOAT, REAL, or
  DOUBLE PRECISION). Do not silently round input using a fixed-scale cast.
  The existing raw BYTEA archive columns need no conversion or migration.

The reset-qualified ordered transaction reader exposes exact integer fee bid
and charged fee properties, plus a JSON-safe fee projection. The
`monetary_values` module provides typed XDR integer decoding and classic
amount formatting. Arbitrary contract event contents remain in original XDR;
this does not infer token semantics from arbitrary integer values.

Protocol reference:
[Stellar amount precision](https://developers.stellar.org/docs/learn/fundamentals/stellar-data-structures/assets#amount-precision)
and [Stellar Asset Contract](https://developers.stellar.org/docs/tokens/stellar-asset-contract#interacting-with-classic-stellar-assets).
