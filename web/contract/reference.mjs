import {routeReset, routeAddress, routeFragment} from "../route-parameters.mjs";
import {parseQuery, indexesForReset, searchIndexes} from "../search/search.mjs";

export function contractDetailHref(reset, contract) {
  try {
    routeReset(reset);
    routeAddress(contract, "C");
  } catch {
    throw new Error("Enter a valid reset date and Stellar C contract address.");
  }
  return "contract.html#reset=" + reset + "&contract=" + contract;
}

export function parseContractDetail(fragment) {
  try {
    const {reset, contract} = routeFragment(fragment, ["reset", "contract"]);
    contractDetailHref(reset, contract);
    return {reset, contract};
  } catch {
    throw new Error("Invalid contract detail reference. Select a reset and contract address.");
  }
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
