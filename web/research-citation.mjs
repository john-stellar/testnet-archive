import {ledgerDetailHref} from "./ledger/ledger-reference.mjs";
import {transactionDetailHref} from "./transaction/transaction-reference.mjs";
import {operationDetailHref} from "./operation/operation-reference.mjs";
import {accountDetailHref} from "./account/account-reference.mjs";
import {contractDetailHref} from "./contract/contract-reference.mjs";
import {assetDetailHref} from "./asset/asset-reference.mjs";
import {historicalDownload, shareDownload} from "./downloads.mjs";
import {validDate} from "./manifest.mjs";

const root = "https://testnet-archive-web.vercel.app/";

// Use the published root and validated builders, not the current browser URL.
// Local origins, unrelated query parameters, and arbitrary index URIs are private.
export function researchCitation(kind, reference, accessed, observation = null) {
  if (!validDate(accessed)) throw new Error("Invalid citation access date.");
  const {reset, sequence, hash, position, operation, account, contract, key} = reference;
  let href, label;
  switch (kind) {
    case "ledger":
      href = ledgerDetailHref(reset, sequence);
      label = "Ledger";
      break;
    case "transaction":
      href = transactionDetailHref(reset, sequence, hash);
      label = "Transaction lookup";
      break;
    case "operation":
      href = operationDetailHref(reset, sequence, hash, position, operation);
      label = "Operation reference";
      break;
    case "account":
      href = accountDetailHref(reset, account);
      label = "Account history";
      break;
    case "contract":
      href = contractDetailHref(reset, contract);
      label = "Contract history";
      break;
    case "asset":
      href = assetDetailHref(reference);
      label = "Asset identity";
      break;
    case "batch":
      href = shareDownload(root, reset, key);
      label = "Source batch reference";
      break;
    default:
      throw new Error("Unknown citation resource.");
  }
  const lines = [
    "Stellar Testnet Archive — " + label,
    "Testnet reset: " + reset,
    "Permanent URL: " + new URL(href, root).href,
    "Accessed (UTC): " + accessed
  ];
  if (observation) {
    const digest = observation.digest;
    lines.push("Recorded artifact SHA-256: " +
      (typeof digest === "string" && /^[0-9a-fA-F]{64}$/.test(digest) && digest.length === 64
        ? digest.toLowerCase() : "Unavailable"));
    // Only cite validated public reset-relative object names. Never copy source_uri
    // (which can contain local paths, credentials, or temporary signatures).
    const source = observation.sourceObject;
    if (typeof source === "string" && source.startsWith(reset + "/")) {
      try {
        const object = historicalDownload(reset, source.slice(reset.length + 1));
        lines.push("Original source object: " + object.reset + "/" + object.key);
      } catch { /* omit unrecognized provenance */ }
    }
    lines.push("Evidence: local index observation; recorded digest is not an independent verification.");
  } else {
    lines.push("Evidence: reference only; availability, historical state, and authenticity are not established by this citation.");
  }
  return lines.join("\n");
}

export function createCitationView(parent, label = "Research citation") {
  const doc = parent.ownerDocument;
  const section = doc.createElement("div");
  section.className = "research-citation";
  section.hidden = true;
  const fieldLabel = doc.createElement("label");
  fieldLabel.textContent = label;
  const field = doc.createElement("textarea");
  field.readOnly = true;
  field.rows = 5;
  fieldLabel.append(field);
  const select = doc.createElement("button");
  select.type = "button";
  select.textContent = "Select citation text";
  const hint = doc.createElement("p");
  hint.className = "hint";
  hint.textContent = "Select and copy the citation to your research notes. No local files or private source URLs are included.";
  select.addEventListener("click", () => {
    field.focus();
    field.select();
  });
  section.append(fieldLabel, select, hint);
  parent.append(section);
  return {
    clear() {
      field.value = "";
      section.hidden = true;
    },
    show(kind, reference, observation = null) {
      field.value = researchCitation(kind, reference, new Date().toISOString().slice(0, 10), observation);
      section.hidden = false;
    }
  };
}

export function appendObservationCitation(parent, kind, reference, observation) {
  createCitationView(parent, "Index observation research citation").show(kind, reference, observation);
}
