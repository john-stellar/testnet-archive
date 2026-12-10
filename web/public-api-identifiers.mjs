import {ledgerDetailHref, parseLedgerDetail} from "./ledger/ledger-reference.mjs";
import {transactionDetailHref, parseTransactionDetail} from "./transaction/transaction-reference.mjs";
import {operationDetailHref, parseOperationDetail} from "./operation/operation-reference.mjs";
import {accountDetailHref, parseAccountDetail} from "./account/account-reference.mjs";
import {contractDetailHref, parseContractDetail} from "./contract/contract-reference.mjs";
import {assetDetailHref, parseAssetDetail} from "./asset/asset-reference.mjs";
import {historicalDownload, readDownload} from "./downloads.mjs";

// The API identifier is the site's origin-independent permanent reference.
// It never includes a storage URL, a scan cursor, or a mutable database ID.
export function publicRecordId(kind, reference) {
  if (!reference || typeof reference !== "object" || Array.isArray(reference)) {
    throw new Error("Invalid public record reference.");
  }
  switch (kind) {
    case "ledger":
      return ledgerDetailHref(reference.reset, reference.sequence);
    case "transaction":
      return transactionDetailHref(reference.reset, reference.sequence, reference.hash);
    case "operation":
      return operationDetailHref(reference.reset, reference.sequence, reference.hash,
        reference.position, reference.operation);
    case "account":
      return accountDetailHref(reference.reset, reference.account);
    case "contract":
      return contractDetailHref(reference.reset, reference.contract);
    case "asset":
      return assetDetailHref(reference);
    case "source-object": {
      const {reset, key} = historicalDownload(reference.reset, reference.key);
      return "downloads.html?" + new URLSearchParams({reset, key});
    }
    default:
      throw new Error("Unknown public record type.");
  }
}

// Parse exact canonical IDs only. A hash-only transaction lookup is not an
// application-position identifier; the legacy transaction route remains a
// lookup, while operation IDs include both transaction and operation positions.
export function parsePublicRecordId(kind, id) {
  if (typeof id !== "string" || id.length > 512) {
    throw new Error("Invalid public record identifier.");
  }
  let parsed;
  switch (kind) {
    case "ledger":
      if (!id.startsWith("ledger.html#")) break;
      parsed = parseLedgerDetail(id.slice("ledger.html".length));
      break;
    case "transaction":
      if (!id.startsWith("transaction.html#")) break;
      parsed = parseTransactionDetail(id.slice("transaction.html".length));
      break;
    case "operation":
      if (!id.startsWith("operation.html#")) break;
      parsed = parseOperationDetail(id.slice("operation.html".length));
      break;
    case "account":
      if (!id.startsWith("account.html#")) break;
      parsed = parseAccountDetail(id.slice("account.html".length));
      break;
    case "contract":
      if (!id.startsWith("contract.html#")) break;
      parsed = parseContractDetail(id.slice("contract.html".length));
      break;
    case "asset":
      if (!id.startsWith("asset.html#")) break;
      parsed = parseAssetDetail(id.slice("asset.html".length));
      break;
    case "source-object":
      if (!id.startsWith("downloads.html?") || id.includes("#")) break;
      parsed = readDownload(id.slice("downloads.html".length));
      if (parsed === null) break;
      parsed = {reset:parsed.reset, key:parsed.key};
      break;
    default:
      throw new Error("Unknown public record type.");
  }
  if (!parsed || publicRecordId(kind, parsed) !== id) {
    throw new Error("Invalid or noncanonical public record identifier.");
  }
  return parsed;
}
