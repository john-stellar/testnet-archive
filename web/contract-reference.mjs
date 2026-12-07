import {validDate} from "./manifest.mjs";
import {parseQuery, indexesForReset, searchIndexes} from "./search.mjs";

export function contractDetailHref(reset, contract) {
  let parsed;
  try {
    if (typeof contract === "string") parsed = parseQuery(contract);
  } catch { /* use the reference-specific error */ }
  if (!validDate(reset) || parsed?.address !== contract || !contract?.startsWith("C")) {
    throw new Error("Enter a valid reset date and Stellar C contract address.");
  }
  return "contract.html#reset=" + reset + "&contract=" + contract;
}

export function parseContractDetail(fragment) {
  const match = /^#reset=(\d{4}-\d{2}-\d{2})&contract=(C[A-Z2-7]{55})$/.exec(fragment);
  if (!match || match[0] !== fragment) throw new Error("Invalid contract detail reference. Select a reset and contract address.");
  const [,reset,contract] = match;
  contractDetailHref(reset,contract);
  return {reset,contract};
}

// A contract identifier alone does not identify historical state across resets.
// References are ledger-level evidence, not proof of deployment or invocation.
export function contractRecord(indexes, reset, contract) {
  contractDetailHref(reset,contract);
  const selected = indexesForReset(indexes,reset);
  let missingAddressMetadata = 0;
  for (const index of selected) {
    for (const ledger of index.ledgers) {
      if (!Object.hasOwn(ledger,"contract_addresses")) missingAddressMetadata++;
    }
  }
  return {reset,contract,indexCount:selected.length,missingAddressMetadata,
    observations:searchIndexes(selected,contract)};
}
