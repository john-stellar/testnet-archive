import {validDate} from "./manifest.mjs";
import {parseQuery} from "./search.mjs";

function address(value, prefix) {
  try {
    return typeof value === "string" && value.startsWith(prefix) && parseQuery(value).address === value;
  } catch {
    return false;
  }
}

// Historical identity is reset-qualified, even for native XLM. The credit
// code is case-sensitive; never identify issued XLM with the native asset.
export function assetDetailHref({reset,type,code = "",issuer = "",id = ""}) {
  if (!validDate(reset)) throw new Error("Enter a valid Testnet reset date.");
  // Distinct canonical asset identities stay stable across independent resets.
  // Preserve the case of issued codes and never infer a pool's reserve assets.
  const params = new URLSearchParams({reset,type});
  if (type === "native" && code === "" && issuer === "" && id === "") {
    // Native XLM has no issuer or identifier.
  } else if (type === "credit" && typeof code === "string" &&
      code.length >= 1 && code.length <= 12 && !/[^A-Za-z0-9]/.test(code) && address(issuer,"G") && id === "") {
    params.set("code",code);
    params.set("issuer",issuer);
  } else if (type === "pool" && code === "" && issuer === "" &&
      typeof id === "string" && id.length === 64 && !/[^a-f0-9]/.test(id)) {
    params.set("id",id);
  } else if (type === "contract" && code === "" && issuer === "" && address(id,"C")) {
    params.set("id",id);
  } else {
    throw new Error("Enter a valid asset type and its corresponding code, issuer, or identifier.");
  }
  return "asset.html#" + params;
}

export function parseAssetDetail(fragment) {
  if (typeof fragment !== "string" || !fragment.startsWith("#")) {
    throw new Error("Invalid asset detail reference.");
  }
  const params = new URLSearchParams(fragment.slice(1));
  const reference = {reset:params.get("reset"),type:params.get("type"),
    code:params.get("code") ?? "",issuer:params.get("issuer") ?? "",id:params.get("id") ?? ""};
  // Reject duplicates, unknown fields, and noncanonical encodings.
  if (assetDetailHref(reference) !== "asset.html" + fragment) {
    throw new Error("Invalid asset detail reference.");
  }
  return reference;
}

export function assetIdentity(reference) {
  assetDetailHref(reference);
  const {reset,type,code,issuer,id} = reference;
  if (type === "native") return {reset,label:"Native XLM",type:"Native",code:"XLM",issuer:null,id:null};
  if (type === "credit") return {reset,label:code + ":" + issuer,
    type:code.length <= 4 ? "Issued asset (alphanum4)" : "Issued asset (alphanum12)",code,issuer,id:null};
  if (type === "pool") return {reset,label:"Liquidity-pool shares",type:"Liquidity-pool shares",code:null,issuer:null,id};
  return {reset,label:"Contract-associated asset",type:"Contract-associated asset",code:null,issuer:null,id};
}
