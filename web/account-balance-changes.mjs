const maxRows = 100;
const scopes = new Map([
  ["fee_processing","Fee processing"], ["transaction_before","Transaction before"],
  ["operation","Operation"], ["transaction_after","Transaction after"],
  ["post_transaction_fee_processing","Post-transaction fee processing"], ["upgrade","Upgrade"]
]);
const mutations = new Map([[0,"Created"],[1,"Updated"],[2,"Removed"],[4,"Restored"]]);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const keys = (value, expected) => object(value) && Object.keys(value).length === expected.length &&
  expected.every(key => Object.hasOwn(value,key));
const uint = value => Number.isSafeInteger(value) && value >= 0 && value <= 0xffffffff;
const int64 = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);

export function validateAccountBalanceChanges(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"account_balance_changes")) return;
  const fail = () => { throw new Error("Invalid account balance changes in search index."); };
  const account = value => typeof value === "string" && value.startsWith("G") && validAddress(value);
  const asset = value => keys(value,["kind"]) && value.kind === "native" ||
    keys(value,["kind","code_hex","issuer"]) && value.kind === "credit" &&
      typeof value.code_hex === "string" && /^(?:[0-9a-f]{8}|[0-9a-f]{24})$/.test(value.code_hex) &&
      account(value.issuer) ||
    keys(value,["kind","pool_id"]) && value.kind === "pool" &&
      typeof value.pool_id === "string" && /^[0-9a-f]{64}$/.test(value.pool_id);
  const snapshot = (value, kind) => value === null ||
    (kind === 0 ? keys(value,["balance"]) :
      keys(value,["balance","limit","flags"]) && int64(value.limit) && uint(value.flags)) &&
    int64(value.balance);
  const map = ledger.account_balance_changes;
  if (!object(map)) fail();
  for (const [address,detail] of Object.entries(map)) {
    if (!account(address) || !keys(detail,["count","rows"]) || !uint(detail.count) ||
        detail.count === 0 || !Array.isArray(detail.rows) ||
        detail.rows.length !== Math.min(detail.count,maxRows)) fail();
    let stream = -1, change = -1;
    for (const row of detail.rows) {
      if (!keys(row,["asset","entry_type","change","before","after","scope","transaction_index",
          "operation_index","upgrade_index","stream_index","change_index"]) ||
          ![0,1].includes(row.entry_type) || !asset(row.asset) ||
          (row.entry_type === 0 && row.asset.kind !== "native") ||
          !mutations.has(row.change) || !snapshot(row.before,row.entry_type) ||
          !snapshot(row.after,row.entry_type) ||
          (row.change === 0 && row.before !== null) ||
          (row.change === 2 ? row.after !== null : row.after === null) ||
          !scopes.has(row.scope) || !uint(row.stream_index) || !uint(row.change_index) ||
          (row.scope === "upgrade" ? row.transaction_index !== null || !uint(row.upgrade_index) :
            !uint(row.transaction_index) || row.transaction_index >= ledger.transaction_hashes.length ||
            row.upgrade_index !== null) ||
          (row.scope === "operation" ? !uint(row.operation_index) : row.operation_index !== null) ||
          row.stream_index < stream || (row.stream_index === stream && row.change_index <= change)) fail();
      stream = row.stream_index;
      change = row.change_index;
    }
  }
}

export function accountBalanceRecord(indexes, reset, account) {
  const rows = [];
  let missing = 0, count = 0;
  if (!account.startsWith("G")) return {rows,missing,count,muxed:true};
  for (const index of indexes) {
    if (index.reset_date !== reset) continue;
    for (const ledger of index.ledgers) {
      if (!Object.hasOwn(ledger,"account_balance_changes")) { missing++; continue; }
      const detail = ledger.account_balance_changes[account];
      if (!detail) continue;
      count += detail.count;
      for (const row of detail.rows) {
        rows.push({...row,sequence:ledger.sequence,source:index.source_uri,digest:index.artifact_sha256,
          hash:row.transaction_index === null ? null : ledger.transaction_hashes[row.transaction_index]});
      }
    }
  }
  rows.sort((a,b) => a.sequence - b.sequence || a.stream_index - b.stream_index ||
    a.change_index - b.change_index);
  return {rows,missing,count,muxed:false};
}

function amountLabel(value) {
  const v = BigInt(value), n = v < 0n ? -v : v;
  return (v < 0n ? "-" : "") + n / 10000000n + "." + String(n % 10000000n).padStart(7,"0");
}
function snapshotLabel(value, absent) {
  if (value === null) return absent ? "Absent" : "Unknown (no prior image)";
  return "Balance " + amountLabel(value.balance) + (Object.hasOwn(value,"limit") ?
    " · Limit " + amountLabel(value.limit) + " · Flags 0x" + value.flags.toString(16) : "");
}
function assetLabel(asset) {
  if (asset.kind === "native") return "XLM";
  if (asset.kind === "pool") return "Liquidity-pool shares " + asset.pool_id;
  const code = String.fromCharCode(...asset.code_hex.match(/../g).map(byte => parseInt(byte,16))).replace(/\x00+$/,"");
  return (/^[A-Za-z0-9]{1,12}$/.test(code) ? code : "Code 0x" + asset.code_hex) + ":" + asset.issuer;
}
export function balanceChangeDetails(row) {
  const position = scopes.get(row.scope) +
    (row.operation_index === null ? "" : " " + (row.operation_index + 1)) +
    (row.upgrade_index === null ? "" : " " + (row.upgrade_index + 1)) +
    " · Stream " + row.stream_index + ", change " + row.change_index +
    (row.hash === null ? "" : " · Transaction " + row.transaction_index + " · " + row.hash);
  return [position, (row.entry_type === 0 ? "Account · " : "Trustline · ") + assetLabel(row.asset),
    mutations.get(row.change), snapshotLabel(row.before,row.change === 0),
    snapshotLabel(row.after,row.change === 2),row.source,row.digest];
}
