// Authorization entries are submitted evidence, not a verified signature or execution trace.
const maxEntries = 8, maxNodes = 16;
const source = "SOROBAN_CREDENTIALS_SOURCE_ACCOUNT";
const address = "SOROBAN_CREDENTIALS_ADDRESS";
const call = "SOROBAN_AUTHORIZED_FUNCTION_TYPE_CONTRACT_FN";
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const exact = (value, keys) => object(value) && Object.keys(value).length === keys.length &&
  keys.every(key => Object.hasOwn(value,key));
const uint = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const enumName = (value,prefix) => typeof value === "string" && value.startsWith(prefix) &&
  /^[A-Z][A-Z0-9_]{0,95}$/.test(value);
const nonce = value => typeof value === "string" && value.length <= 20 &&
  /^(?:0|-?[1-9][0-9]*)$/.test(value) &&
  BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);
const fail = () => { throw new Error("Invalid contract authorization in search index."); };

export function validateContractAuthorization(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_operation_authorizations")) return;
  const map = ledger.transaction_operation_authorizations;
  if (!object(map)) fail();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key,(counts.get(key) ?? 0) + 1);
  }
  function validTarget(row) {
    if (!object(row) || !enumName(row.type,"SC_ADDRESS_TYPE_")) return false;
    const prefix = {SC_ADDRESS_TYPE_ACCOUNT:"G",SC_ADDRESS_TYPE_CONTRACT:"C"}[row.type];
    if (prefix) return exact(row,["type","address"]) && typeof row.address === "string" &&
      row.address.startsWith(prefix) && validAddress(row.address);
    return exact(row,["type","address_xdr"]) && typeof row.address_xdr === "string" &&
      row.address_xdr.length >= 8 && row.address_xdr.length <= 256 &&
      /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(row.address_xdr);
  }
  function validTree(nodes) {
    if (!Array.isArray(nodes) || nodes.length < 1 || nodes.length > maxNodes) return false;
    const stack = [];
    for (let i = 0; i < nodes.length; i++) {
      const node = nodes[i];
      while (stack.length && stack.at(-1).remaining === 0) stack.pop();
      if (i && !stack.length) return false;
      const parent = i ? stack.at(-1).position : null;
      if (!object(node) || node.parent !== parent || !uint(node.child_count) ||
          !enumName(node.kind,"SOROBAN_AUTHORIZED_FUNCTION_TYPE_")) return false;
      const keys = ["parent","kind","child_count"];
      if (node.kind === call) {
        keys.push("target","function_hex","argument_count");
        if (!validTarget(node.target) || typeof node.function_hex !== "string" ||
            !/^(?:[0-9a-f]{2}){0,32}$/.test(node.function_hex) || !uint(node.argument_count)) return false;
      }
      if (!exact(node,keys)) return false;
      if (i) stack.at(-1).remaining--;
      stack.push({position:i,remaining:node.child_count});
    }
    return nodes.length === maxNodes || stack.every(item=>item.remaining === 0);
  }
  for (const [hash,vector] of Object.entries(map)) {
    const hosts = ledger.transaction_operation_host_functions?.[hash];
    if (counts.get(hash) !== 1 || !Array.isArray(hosts) || !Array.isArray(vector) ||
        vector.length !== hosts.length) fail();
    for (let i = 0; i < vector.length; i++) {
      const entries = vector[i], host = hosts[i];
      if (!host) {
        if (entries !== null) fail();
        continue;
      }
      if (!Array.isArray(entries) || entries.length !== Math.min(host.authorization_count,maxEntries)) fail();
      for (const entry of entries) {
        if (!object(entry) || !enumName(entry.credentials,"SOROBAN_CREDENTIALS_") ||
            !validTree(entry.invocations)) fail();
        const keys = ["credentials","invocations"];
        if (entry.credentials === address) {
          keys.push("authorizer","nonce","expiration_ledger","signature_type");
          if (!validTarget(entry.authorizer) || !nonce(entry.nonce) || !uint(entry.expiration_ledger) ||
              !enumName(entry.signature_type,"SCV_")) fail();
        }
        if (!exact(entry,keys)) fail();
      }
    }
  }
}

function targetText(target) {
  return target.address ?? (target.type + " XDR " + target.address_xdr);
}
function symbol(hex) {
  const name = String.fromCharCode(...(hex.match(/../g) ?? []).map(byte=>parseInt(byte,16)));
  return /^[A-Za-z0-9_]+$/.test(name) ? name : "0x" + hex;
}
export function contractAuthorizationSummary(ledger,hash) {
  const hosts = ledger.transaction_operation_host_functions?.[hash] ?? [];
  const vector = ledger.transaction_operation_authorizations?.[hash];
  const summaries = [];
  for (let i = 0; i < hosts.length; i++) {
    const host = hosts[i];
    if (!host) continue;
    const prefix = "Operation " + i + " submitted authorization (not verified): ";
    if (host.authorization_count === 0) {
      summaries.push(prefix + "No entries");
      continue;
    }
    if (!vector) {
      summaries.push(prefix + host.authorization_count + " entry/entries; details unavailable — regenerate from XDR");
      continue;
    }
    const entries = vector[i];
    for (let j = 0; j < entries.length; j++) {
      const entry = entries[j];
      let credential = entry.credentials;
      if (credential === source) credential = "Source account " + host.source;
      if (entry.credentials === address) credential = "Address " + targetText(entry.authorizer) +
        ", nonce " + entry.nonce + ", signature expiration ledger " + entry.expiration_ledger +
        ", signature type " + entry.signature_type;
      const nodes = entry.invocations.map((node,k) => "node " + k +
        (node.parent === null ? " (root)" : " (parent " + node.parent + ")") + ": " +
        (node.kind === call ? targetText(node.target) + "." + symbol(node.function_hex) +
          " (" + node.argument_count + " argument(s))" : node.kind) + ", " + node.child_count + " child call(s)");
      const total = entry.invocations.reduce((n,node)=>n+node.child_count,1);
      if (total > nodes.length) nodes.push("Tree preview truncated — consult source XDR");
      summaries.push(prefix + "entry " + j + ": " + credential + "; authorized invocation tree: " + nodes.join("; "));
    }
    if (entries.length < host.authorization_count) summaries.push(prefix + "Showing " + entries.length +
      " of " + host.authorization_count + " entries — consult source XDR");
  }
  return summaries;
}
