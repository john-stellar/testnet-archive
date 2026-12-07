const fields = {
  CHANGE_TRUST:["source","asset","limit","status","changes"],
  ALLOW_TRUST:["source","trustor","code_hex","authorize","status","changes"],
  SET_TRUST_LINE_FLAGS:["source","trustor","asset","set_flags","clear_flags","status","changes"]
};
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const keys = (value, expected) => object(value) && Object.keys(value).length === expected.length &&
  expected.every(key => Object.hasOwn(value,key));
const uint32 = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const int64 = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);
const code = value => typeof value === "string" && /^(?:[0-9a-f]{8}|[0-9a-f]{24})$/.test(value);
const statuses = ["unavailable","failed","rolled-back","success"];

export function validateOperationTrustlines(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_operation_trustlines")) return;
  const fail = () => { throw new Error("Invalid operation trustline details in search index."); };
  const account = (value, muxed = false) => typeof value === "string" &&
    (muxed ? /^[GM]/ : /^G/).test(value) && validAddress(value);
  const asset = value => keys(value,["kind"]) && value.kind === "native" ||
    keys(value,["kind","code_hex","issuer"]) && value.kind === "credit" &&
      code(value.code_hex) && account(value.issuer) ||
    keys(value,["kind","pool_id"]) && value.kind === "pool" &&
      typeof value.pool_id === "string" && /^[a-f0-9]{64}$/.test(value.pool_id);
  const snapshot = value => value === null || keys(value,["limit","flags"]) &&
    int64(value.limit) && uint32(value.flags);
  const changes = value => {
    if (!keys(value,["count","rows"]) || !uint32(value.count) ||
        !Array.isArray(value.rows) || value.rows.length !== Math.min(value.count,100)) return false;
    let previous = -1;
    for (const row of value.rows) {
      if (!keys(row,["account","asset","change_index","change","before","after"]) ||
          !account(row.account) || !asset(row.asset) || !uint32(row.change_index) ||
          row.change_index <= previous || ![0,1,2,4].includes(row.change) ||
          !snapshot(row.before) || !snapshot(row.after) ||
          (row.change === 2 ? row.after !== null : row.after === null)) return false;
      previous = row.change_index;
    }
    return true;
  };
  const map = ledger.transaction_operation_trustlines;
  if (!object(map)) fail();
  for (const [hash,vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) fail();
    for (const [i,row] of vector.entries()) {
      const type = types[i], expected = Object.hasOwn(fields,type) ? fields[type] : null;
      if (!expected) { if (row !== null) fail(); continue; }
      if (!keys(row,expected) || !account(row.source,true) || !statuses.includes(row.status) ||
          (row.changes !== null && (row.status !== "success" || !changes(row.changes)))) fail();
      if (type === "CHANGE_TRUST") {
        if (!asset(row.asset) || !int64(row.limit)) fail();
      } else if (type === "ALLOW_TRUST") {
        if (!account(row.trustor) || !code(row.code_hex) || !uint32(row.authorize)) fail();
      } else if (!account(row.trustor) || !asset(row.asset) || row.asset.kind === "pool" ||
          !uint32(row.set_flags) || !uint32(row.clear_flags)) fail();
    }
  }
}

function codeLabel(hex) {
  const value = String.fromCharCode(...hex.match(/../g).map(byte => parseInt(byte,16))).replace(/\x00+$/,"");
  return /^[A-Za-z0-9]{1,12}$/.test(value) ? value : "code 0x" + hex;
}
function assetLabel(asset) {
  if (asset.kind === "pool") return "Pool shares " + asset.pool_id;
  if (asset.kind === "native") return "XLM";
  return codeLabel(asset.code_hex) + ":" + asset.issuer;
}
function limitLabel(units) {
  const v = BigInt(units), n = v < 0n ? -v : v;
  return (v < 0n ? "-" : "") + n / 10000000n + "." + String(n % 10000000n).padStart(7,"0");
}
function flagsLabel(flags) {
  const labels = [];
  if (flags & 1) labels.push("authorized");
  if (flags & 2) labels.push("authorized to maintain liabilities");
  if (flags & 4) labels.push("clawback enabled");
  const unknown = (flags & ~7) >>> 0;
  if (unknown) labels.push("unknown bits 0x" + unknown.toString(16));
  return "0x" + flags.toString(16) + " (" + (labels.join(", ") || "none") + ")";
}
function snapshotLabel(snapshot, absent) {
  return snapshot === null ? (absent ? "absent" : "unknown") :
    "limit " + limitLabel(snapshot.limit) + ", flags " + flagsLabel(snapshot.flags);
}

export function trustlineSummary(type,row) {
  if (!Object.hasOwn(fields,type)) return "Not applicable";
  if (!row) return "Unavailable — regenerate from XDR";
  const parts = ["Source " + row.source];
  if (type === "CHANGE_TRUST") {
    parts.push(assetLabel(row.asset), row.limit === "0" ? "Removal request (limit 0)" :
      "Create or modify request · limit " + limitLabel(row.limit));
  } else if (type === "ALLOW_TRUST") {
    const auth = ["revoke authorization","authorize","authorize to maintain liabilities"][row.authorize] || "unrecognized";
    parts.push("Trustor " + row.trustor, codeLabel(row.code_hex) + " (source issuer)",
      "Requested authorization: " + auth + " (" + row.authorize + ")");
  } else {
    parts.push("Trustor " + row.trustor,assetLabel(row.asset),
      "Set flags " + flagsLabel(row.set_flags), "Clear flags " + flagsLabel(row.clear_flags));
  }
  parts.push({unavailable:"Recorded result unavailable",failed:"Operation failed",
    "rolled-back":"Rolled back",success:"Recorded operation success"}[row.status]);
  if (row.changes === null) return [...parts,"Committed trustline changes unavailable"].join(" · ");
  parts.push(row.changes.count + " recorded trustline mutation(s)");
  const names = {0:"Created",1:"Updated",2:"Removed",4:"Restored"};
  for (const change of row.changes.rows) {
    parts.push(names[change.change] + " " + change.account + " " + assetLabel(change.asset) +
      ": " + snapshotLabel(change.before,change.change === 0) + " → " +
      snapshotLabel(change.after,change.change === 2));
  }
  if (row.changes.count > row.changes.rows.length) parts.push("Preview limited to 100 mutations");
  return parts.join(" · ");
}
