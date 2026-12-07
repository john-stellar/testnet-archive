const create = "HOST_FUNCTION_TYPE_CREATE_CONTRACT";
const createV2 = "HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2";
const uint = value => Number.isSafeInteger(value) && value >= 0;
const success = result => result?.code === 0 || result?.code === 1;
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const hex = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const wasm = "CONTRACT_EXECUTABLE_WASM";
const sac = "CONTRACT_EXECUTABLE_STELLAR_ASSET";

function validMetadata(row) {
  if (!Object.hasOwn(row,"metadata")) return Object.keys(row).length === 3;
  const m = row.metadata;
  return Object.keys(row).length === 4 && object(m) && Object.keys(m).length === 3 &&
    uint(m.last_modified_ledger) && m.last_modified_ledger <= 0xffffffff &&
    ((m.executable_type === wasm && hex(m.wasm_sha256)) ||
     (m.executable_type === sac && m.wasm_sha256 === null));
}

export function validateContractDeployments(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_contract_deployments")) return;
  const map = ledger.transaction_contract_deployments;
  const fail = () => { throw new Error("Invalid contract deployments in search index."); };
  if (!map || typeof map !== "object" || Array.isArray(map)) fail();
  const counts = new Map();
  for (const hash of ledger.transaction_hashes) {
    const key = hash.toLowerCase();
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  for (const [hash, rows] of Object.entries(map)) {
    if (counts.get(hash) !== 1 || !Array.isArray(rows) ||
        (rows.length && !success(ledger.transaction_results?.[hash]))) fail();
    let operation = -1, change = -1;
    for (const row of rows) {
      if (!object(row) || !validMetadata(row) ||
          typeof row.address !== "string" || !row.address.startsWith("C") ||
          !validAddress(row.address) || !ledger.contract_addresses?.includes(row.address) ||
          !uint(row.operation_index) || !uint(row.change_index) ||
          row.operation_index < operation ||
          (row.operation_index === operation && row.change_index <= change)) fail();
      operation = row.operation_index;
      change = row.change_index;
    }
  }
}

// A derived address is a submitted target, not proof of creation. An instance
// creation in successful transaction metadata also captures nested deployments.
export function contractCreationActivity(ledger, hash, address) {
  const activity = [];
  const tx = ledger.transaction_results?.[hash];
  const hosts = ledger.transaction_operation_host_functions?.[hash] ?? [];
  for (let i = 0; i < hosts.length; i++) {
    const host = hosts[i];
    if (!host || (host.kind !== create && host.kind !== createV2) ||
        host.derived_contract !== address) continue;
    const result = ledger.transaction_operation_results?.[hash]?.[i];
    const outcome = tx?.code < 0 || result?.applied === false
      ? "Not applied" : success(tx) && result?.applied
        ? "Applied" : "Application outcome unavailable";
    const executable = host.wasm_sha256 ? "Wasm SHA-256: " + host.wasm_sha256 :
      "Stellar Asset Contract";
    const preimage = host.asset
      ? "Asset: " + (host.asset.kind === "native" ? "XLM" :
        "code 0x" + host.asset.code_hex + ":" + host.asset.issuer)
      : "Deployer address XDR: " + host.deployer_xdr + " · Salt: " + host.salt;
    activity.push("Submitted " + (host.kind === createV2 ? "create-contract-v2" : "create-contract") +
      " (operation " + i + ") · " + outcome + " · " + executable +
      " · Submitted source: " + host.source + " · " + preimage +
      " · Constructor arguments: " + host.constructor_argument_count);
  }
  for (const row of ledger.transaction_contract_deployments?.[hash] ?? []) {
    if (row.address !== address) continue;
    const m = row.metadata;
    const details = !m ? "Deployment executable metadata unavailable — regenerate from XDR"
      : (m.executable_type === wasm ? "Recorded Wasm SHA-256: " + m.wasm_sha256
        : "Recorded Stellar Asset Contract (no Wasm hash)") +
        " · Instance last-modified ledger: " + m.last_modified_ledger;
    activity.push("Recorded contract instance creation (operation " +
      row.operation_index + ", change " + row.change_index + ") · " + details);
  }
  return activity;
}
