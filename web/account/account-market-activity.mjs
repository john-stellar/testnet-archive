import {accountDetailHref} from "./account-reference.mjs";
import {indexesForReset} from "../search/search.mjs";
import {ledgerDetailHref} from "../ledger/ledger-reference.mjs";
import {offerClaimSummary, offerSummary} from "../operation/operation-offers.mjs";
import {operationResultSummary} from "../operation/operation-results.mjs";
import {transferSummary} from "../operation/operation-transfers.mjs";
import {trustlineSummary} from "../operation/operation-trustlines.mjs";

const offerTypes = new Set(["MANAGE_SELL_OFFER","MANAGE_BUY_OFFER","CREATE_PASSIVE_SELL_OFFER"]);
const poolTypes = new Set(["LIQUIDITY_POOL_DEPOSIT","LIQUIDITY_POOL_WITHDRAW"]);
const pageSize = 50;

// Rows describe index observations, not reconstructed account state. Never
// infer ownership from a submitted operation's untyped account associations.
export function accountMarketActivity(indexes,reset,account) {
  accountDetailHref(reset,account);
  const selected = indexesForReset(indexes,reset);
  const rows = [];
  let incompleteLedgers = 0;
  for (const [ordinal,index] of selected.entries()) {
    for (const ledger of index.ledgers) {
      let incomplete = false;
      for (const [position,rawHash] of ledger.transaction_hashes.entries()) {
        const hash = rawHash.toLowerCase();
        const types = ledger.transaction_operations?.[hash];
        if (!types) {
          incomplete = true;
          continue;
        }
        for (const [operation,type] of types.entries()) {
          const accounts = ledger.transaction_operation_accounts?.[hash]?.[operation];
          const referenced = accounts?.includes(account);
          const base = {reset,sequence:ledger.sequence,ordinal,position,hash,operation,type,
            source:index.source_uri,digest:index.artifact_sha256};
          if (offerTypes.has(type)) {
            const offer = ledger.transaction_operation_offers?.[hash]?.[operation];
            if (!accounts || !offer || !offer.result) incomplete = true;
            if (referenced) rows.push({...base,kind:"offer",offer});
            for (const [claimIndex,claim] of (offer?.result?.claims ?? []).entries()) {
              const seller = claim.kind !== 2 && claim.seller === account;
              if (seller || referenced) rows.push({...base,kind:"claim",claimIndex,claim,seller,
                committed:offer.result.committed});
            }
          } else if (poolTypes.has(type)) {
            const transfer = ledger.transaction_operation_transfers?.[hash]?.[operation];
            const result = ledger.transaction_operation_results?.[hash]?.[operation];
            if (!accounts || !transfer || !result) incomplete = true;
            if (referenced || transfer?.source === account) rows.push({...base,kind:"pool",transfer,result});
          } else if (type === "CHANGE_TRUST") {
            const trustline = ledger.transaction_operation_trustlines?.[hash]?.[operation];
            if (!trustline) incomplete = true;
            if (trustline?.asset.kind !== "pool") continue;
            if (!accounts || trustline.status === "unavailable" ||
                (trustline.status === "success" && !trustline.changes)) incomplete = true;
            if (referenced || trustline.source === account ||
                trustline.changes?.rows.some(change => change.account === account)) {
              rows.push({...base,kind:"pool-trustline",trustline});
            }
          }
        }
      }
      if (incomplete) incompleteLedgers++;
    }
  }
  rows.sort((a,b) => a.sequence-b.sequence || a.ordinal-b.ordinal ||
    a.position-b.position || a.operation-b.operation);
  return {rows,indexCount:selected.length,incompleteLedgers};
}

export function accountMarketDescription(row) {
  if (row.kind === "offer") return ["Offer operation reference",offerSummary(row.type,row.offer,false)];
  if (row.kind === "claim") {
    const association = row.seller ? "Exact seller" :
      row.claim.kind === 2 ? "Pool claim in referenced offer" : "Trade claim in referenced offer";
    return [association + " · claim " + row.claimIndex,
      (row.committed ? "Committed trade claim · " : "Rolled-back claim (not a committed trade) · ") +
      offerClaimSummary(row.claim)];
  }
  if (row.kind === "pool-trustline") return ["Pool-share trustline reference",
    trustlineSummary(row.type,row.trustline)];
  return ["Pool operation reference",transferSummary(row.type,row.transfer) + " · " +
    operationResultSummary(row.result)];
}

export function createAccountMarketView(section) {
  const doc = section.ownerDocument;
  const status = section.querySelector("#account-market-status");
  const body = section.querySelector("#account-market-rows");
  const previous = section.querySelector("#previous-account-market");
  const next = section.querySelector("#next-account-market");
  const heading = section.querySelector("h2");
  let activity = null, page = 0;

  function clear() {
    activity = null;
    page = 0;
    section.hidden = true;
    status.textContent = "";
    body.replaceChildren();
    previous.disabled = next.disabled = true;
  }
  function render() {
    const start = page * pageSize, end = Math.min(start + pageSize,activity.rows.length);
    const fragment = doc.createDocumentFragment();
    for (const row of activity.rows.slice(start,end)) {
      const tr = doc.createElement("tr");
      const link = doc.createElement("a");
      link.href = ledgerDetailHref(row.reset,row.sequence);
      link.textContent = String(row.sequence);
      const [label,description] = accountMarketDescription(row);
      const tx = row.hash + " · transaction " + row.position + " · operation " +
        row.operation + " (zero-based) · " + row.type;
      for (const value of [link,tx,label,description,row.source,row.digest]) {
        const td = doc.createElement("td");
        if (typeof value === "string") td.textContent = value;
        else td.append(value);
        tr.append(td);
      }
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
    previous.disabled = page === 0;
    next.disabled = end >= activity.rows.length;
    status.textContent = !activity.indexCount ? "No selected indexes for this reset." :
      (activity.rows.length ? "Records " + (start+1) + "–" + end + " of " + activity.rows.length :
        "No matching market activity found") + " in " + activity.indexCount + " selected index(es).";
    if (activity.incompleteLedgers) status.textContent += " " + activity.incompleteLedgers +
      " ledger observation(s) have incomplete market metadata; regenerate those indexes from XDR.";
    status.textContent += " Other archived batches may contain additional activity.";
    section.hidden = false;
  }
  for (const [button,direction] of [[previous,-1],[next,1]]) {
    button.addEventListener("click",() => {
      if (!activity || button.disabled) return;
      page += direction;
      render();
      heading.focus();
    });
  }
  return {clear,load(indexes,reset,account) {
    clear();
    activity = accountMarketActivity(indexes,reset,account);
    render();
  }};
}
