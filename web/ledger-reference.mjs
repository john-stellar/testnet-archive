import {validDate} from "./manifest.mjs";

export function ledgerDetailHref(reset, sequence) {
  if (!validDate(reset) || !Number.isInteger(sequence) || sequence < 2 || sequence > 4294967295) {
    throw new Error("Invalid reset-qualified ledger reference.");
  }
  return "ledger.html#reset=" + reset + "&ledger=" + sequence;
}

export function parseLedgerDetail(fragment) {
  const match = /^#reset=(\d{4}-\d{2}-\d{2})&ledger=([1-9][0-9]{0,9})$/.exec(fragment);
  if (!match || match[0] !== fragment) throw new Error("Invalid ledger detail reference. Open a ledger from the explorer.");
  const reset = match[1], sequence = Number(match[2]);
  ledgerDetailHref(reset, sequence);
  return {reset, sequence};
}
