import {parseQuery} from "../search/search.mjs";

// Classic asset identity is exact and case-sensitive. Pool IDs identify
// participation in that pool, not the identities of its reserve assets.
export function assetActivityFilter(value = "") {
  value = value.trim();
  if (!value || value === "XLM") return value;
  if (/^pool:[0-9a-f]{64}$/.test(value)) return value;
  const match = /^([A-Za-z0-9]{1,12}):(G[A-Z2-7]{55})$/.exec(value);
  if (match) {
    try {
      if (parseQuery(match[2]).address === match[2]) return value;
    } catch { /* report the asset-specific error */ }
  }
  throw new Error("Enter XLM, a case-sensitive asset code:G issuer address, or pool: followed by a lowercase 64-digit hexadecimal pool ID.");
}

function transferAssetLabel(asset) {
  if (asset?.kind === "native") return "XLM";
  if (asset?.kind !== "credit") return null;
  const code = String.fromCharCode(...asset.code_hex.match(/../g).map(byte => parseInt(byte,16))).replace(/\x00+$/, "");
  // Do not confuse invalid XDR code widths with canonical issued assets.
  if (!/^[A-Za-z0-9]{1,12}$/.test(code) ||
      asset.code_hex.length !== (code.length <= 4 ? 8 : 24)) return null;
  return code + ":" + asset.issuer;
}

export function matchesAssetActivity(type, transfer, offer, asset) {
  if (!asset) return true;
  const pool = asset.startsWith("pool:") ? asset.slice(5) : null;
  if (transfer) {
    if (pool && transfer.pool_id === pool) return true;
    if (asset === "XLM" && type === "ACCOUNT_MERGE") return true;
    const assets = [transfer.asset, transfer.send_asset, transfer.dest_asset, ...(transfer.path ?? [])];
    if (assets.some(value => transferAssetLabel(value) === asset)) return true;
  }
  if (!offer) return false;
  if (offer.selling === asset || offer.buying === asset ||
      offer.result?.remaining?.selling === asset || offer.result?.remaining?.buying === asset) return true;
  return offer.result?.claims?.some(claim => claim.sold === asset || claim.bought === asset ||
    (pool !== null && claim.pool_id === pool)) ?? false;
}
