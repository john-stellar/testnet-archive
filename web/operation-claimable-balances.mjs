const create = "CREATE_CLAIMABLE_BALANCE";
const kinds = [create,"CLAIM_CLAIMABLE_BALANCE","CLAWBACK_CLAIMABLE_BALANCE"];
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const keys = (value, expected) => object(value) && Object.keys(value).length === expected.length &&
  expected.every(key => Object.hasOwn(value,key));
const int64 = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);
const balanceId = value => typeof value === "string" && /^00000000[0-9a-f]{64}$/.test(value);

function predicateValid(value, depth = 0) {
  if (!object(value) || depth > 32) return false;
  if (value.kind === "truncated") return depth === 32 && keys(value,["kind"]);
  if (value.kind === "unconditional") return keys(value,["kind"]);
  if (["absolute","relative"].includes(value.kind)) return keys(value,["kind","seconds"]) && int64(value.seconds);
  if (!["and","or","not"].includes(value.kind) || !keys(value,["kind","children"]) ||
      !Array.isArray(value.children) || value.children.length > (value.kind === "not" ? 1 : 2)) return false;
  return value.children.every(child => predicateValid(child,depth + 1));
}

export function validateOperationClaimableBalances(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_operation_claimable_balances")) return;
  const fail = () => { throw new Error("Invalid claimable balance operation details in search index."); };
  const account = (value,muxed = false) => typeof value === "string" &&
    (muxed ? /^[GM]/ : /^G/).test(value) && validAddress(value);
  const asset = value => keys(value,["kind"]) && value.kind === "native" ||
    keys(value,["kind","code_hex","issuer"]) && value.kind === "credit" &&
    typeof value.code_hex === "string" && /^(?:[0-9a-f]{8}|[0-9a-f]{24})$/.test(value.code_hex) &&
    account(value.issuer);
  const map = ledger.transaction_operation_claimable_balances;
  if (!object(map)) fail();
  for (const [hash,vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) fail();
    for (const [i,row] of vector.entries()) {
      const type = types[i];
      if (!kinds.includes(type)) { if (row !== null) fail(); continue; }
      const expected = type === create ? ["source","asset","amount","claimants","result"] :
        ["source","balance_id","result"];
      if (!keys(row,expected) || !account(row.source,true)) fail();
      if (type === create) {
        if (!asset(row.asset) || !int64(row.amount) || !Array.isArray(row.claimants) || row.claimants.length > 10 ||
            !row.claimants.every(c => keys(c,["destination","predicate"]) && account(c.destination) &&
              predicateValid(c.predicate))) fail();
      } else if (!balanceId(row.balance_id)) fail();
      const result = row.result;
      if (result !== null) {
        if (!keys(result,["code","status","balance_id"]) || typeof result.code !== "string" ||
            !/^(?:[A-Z][A-Z0-9_]{0,79}|op[A-Z][A-Z0-9_]{0,79})$/.test(result.code) ||
            !["success","rolled-back","failed"].includes(result.status) ||
            (result.status !== "failed") !== (result.code === type + "_SUCCESS") ||
            (type === create && result.status !== "failed" ? !balanceId(result.balance_id) : result.balance_id !== null)) fail();
      }
    }
  }
}

function predicateLabel(predicate) {
  if (predicate.kind === "unconditional") return "unconditional";
  if (predicate.kind === "truncated") return "deeper predicate omitted";
  if (predicate.kind === "absolute") return "before Unix time " + predicate.seconds;
  if (predicate.kind === "relative") return "before " + predicate.seconds + " seconds after creation";
  return predicate.kind.toUpperCase() + "(" + (predicate.children.map(predicateLabel).join(", ") || "no operands") + ")";
}

export function claimableBalanceSummary(type,row) {
  if (!kinds.includes(type)) return "Not applicable";
  if (!row) return "Unavailable — regenerate from XDR";
  const parts = ["Source " + row.source];
  if (type === create) {
    parts.push("Create request", row.claimants.length + " submitted claimant(s)");
    for (const claimant of row.claimants) parts.push(claimant.destination + ": " + predicateLabel(claimant.predicate));
  } else {
    parts.push(type === "CLAIM_CLAIMABLE_BALANCE" ? "Claim request" : "Clawback request",
      "Balance ID " + row.balance_id);
  }
  if (!row.result) return [...parts,"Recorded result unavailable"].join(" · ");
  const result = row.result;
  parts.push({success:"Recorded operation success",failed:"Operation failed",
    "rolled-back":"Rolled back"}[result.status] + " (" + result.code + ")");
  if (result.balance_id !== null) parts.push((result.status === "success" ? "Created balance ID " :
    "Uncommitted result balance ID ") + result.balance_id);
  return parts.join(" · ");
}
