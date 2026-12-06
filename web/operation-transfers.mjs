const fields = {
  PAYMENT: ["source","destination","asset","amount"],
  CREATE_ACCOUNT: ["source","destination","asset","amount"],
  CLAWBACK: ["source","destination","asset","amount"],
  CREATE_CLAIMABLE_BALANCE: ["source","asset","amount"],
  ACCOUNT_MERGE: ["source","destination"],
  LIQUIDITY_POOL_DEPOSIT: ["source","pool_id","max_amount_a","max_amount_b","min_price","max_price"],
  LIQUIDITY_POOL_WITHDRAW: ["source","pool_id","shares","min_amount_a","min_amount_b"],
  PATH_PAYMENT_STRICT_SEND: ["source","destination","send_asset","dest_asset","send_amount","dest_amount","path"],
  PATH_PAYMENT_STRICT_RECEIVE: ["source","destination","send_asset","dest_asset","send_amount","dest_amount","path"]
};
const missing = "Unavailable in this index — regenerate from XDR";
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const integer = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) && BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);

// Even malformed submitted prices retain their signed XDR components.
const price = value => Array.isArray(value) && value.length === 2 &&
  value.every(part => Number.isInteger(part) && part >= -2147483648 && part <= 2147483647);

export function validateOperationTransfers(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_operation_transfers")) return;
  const map = ledger.transaction_operation_transfers;
  const fail = () => { throw new Error("Invalid operation transfers in search index."); };
  const account = value => typeof value === "string" && /^[GM]/.test(value) && validAddress(value);
  const asset = value => object(value) && (
    (value.kind === "native" && Object.keys(value).length === 1) ||
    (value.kind === "credit" && Object.keys(value).length === 3 &&
      typeof value.code_hex === "string" && /^(?:[0-9a-f]{8}|[0-9a-f]{24})$/.test(value.code_hex) &&
      typeof value.issuer === "string" && value.issuer.startsWith("G") && validAddress(value.issuer))
  );
  if (!object(map)) fail();
  for (const [hash, vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) fail();
    for (let i = 0; i < vector.length; i++) {
      const row = vector[i], expected = Object.hasOwn(fields, types[i]) ? fields[types[i]] : null;
      if (row === null) continue;
      if (!expected || !object(row) || Object.keys(row).length !== expected.length ||
          expected.some(key => !Object.hasOwn(row,key))) fail();
      for (const key of expected) {
        const value = row[key];
        if (key === "source" || key === "destination") { if (!account(value)) fail(); }
        else if (key === "pool_id") { if (typeof value !== "string" || !/^[0-9a-f]{64}$/.test(value)) fail(); }
        else if (key === "min_price" || key === "max_price") { if (!price(value)) fail(); }
        else if (key === "path") { if (!Array.isArray(value) || value.length > 5 || !value.every(asset)) fail(); }
        else if (key.endsWith("asset")) { if (!asset(value)) fail(); }
        else if (!integer(value)) fail();
      }
      if (types[i] === "CREATE_ACCOUNT" && (row.asset.kind !== "native" || !row.destination.startsWith("G"))) fail();
    }
  }
}

function assetLabel(asset) {
  if (asset.kind === "native") return "XLM";
  const bytes = asset.code_hex.match(/../g).map(byte => parseInt(byte,16));
  const code = String.fromCharCode(...bytes).replace(/\x00+$/, "");
  const label = /^[A-Za-z0-9]{1,12}$/.test(code) ? code : "code 0x" + asset.code_hex;
  return label + ":" + asset.issuer;
}

function decimalAmount(units) {
  const value = BigInt(units), absolute = value < 0n ? -value : value;
  const decimal = (value < 0n ? "-" : "") + absolute / 10000000n + "." +
    String(absolute % 10000000n).padStart(7,"0");
  return decimal;
}

function amountLabel(units, asset) {
  return decimalAmount(units) + " " + assetLabel(asset);
}

export function transferSummary(type, row) {
  if (!Object.hasOwn(fields,type)) return "—";
  if (!row) return missing;
  const prefix = "Source: " + row.source + "; ";
  if (type === "LIQUIDITY_POOL_DEPOSIT" || type === "LIQUIDITY_POOL_WITHDRAW") {
    const pool = prefix + "Pool ID: " + row.pool_id + "; ";
    if (type === "LIQUIDITY_POOL_DEPOSIT") {
      return pool + "Deposit maximum asset A: " + decimalAmount(row.max_amount_a) +
        "; Deposit maximum asset B: " + decimalAmount(row.max_amount_b) +
        "; Minimum price (A/B): " + row.min_price.join("/") +
        "; Maximum price (A/B): " + row.max_price.join("/");
    }
    return pool + "Shares to redeem: " + decimalAmount(row.shares) +
      "; Withdraw minimum asset A: " + decimalAmount(row.min_amount_a) +
      "; Withdraw minimum asset B: " + decimalAmount(row.min_amount_b);
  }
  if (type === "PATH_PAYMENT_STRICT_SEND" || type === "PATH_PAYMENT_STRICT_RECEIVE") {
    const strictSend = type === "PATH_PAYMENT_STRICT_SEND";
    return prefix + "Destination: " + row.destination + "; " +
      (strictSend ? "Send exact: " : "Send maximum: ") + amountLabel(row.send_amount,row.send_asset) + "; " +
      (strictSend ? "Receive minimum: " : "Receive exact: ") + amountLabel(row.dest_amount,row.dest_asset) +
      "; Path: " + (row.path.length ? row.path.map(assetLabel).join(" → ") : "No intermediate assets");
  }
  if (type === "ACCOUNT_MERGE") return prefix + "Destination: " + row.destination + "; XLM balance (amount not specified)";
  if (type === "CLAWBACK") return prefix + "Clawback from: " + row.destination + "; Amount: " + amountLabel(row.amount,row.asset);
  if (type === "CREATE_CLAIMABLE_BALANCE") return prefix + "Claimable balance funding: " + amountLabel(row.amount,row.asset);
  return prefix + "Destination: " + row.destination + "; " +
    (type === "CREATE_ACCOUNT" ? "Starting balance: " : "Amount: ") + amountLabel(row.amount,row.asset);
}
