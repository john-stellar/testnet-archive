import {validInvocationArguments, invocationArgumentSummary} from "../invocation/invocation-arguments.mjs";

const invoke = "HOST_FUNCTION_TYPE_INVOKE_CONTRACT";
const upload = "HOST_FUNCTION_TYPE_UPLOAD_CONTRACT_WASM";
const create = "HOST_FUNCTION_TYPE_CREATE_CONTRACT";
const createV2 = "HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2";
const wasm = "CONTRACT_EXECUTABLE_WASM";
const sac = "CONTRACT_EXECUTABLE_STELLAR_ASSET";
const fromAsset = "CONTRACT_ID_PREIMAGE_FROM_ASSET";
const fromAddress = "CONTRACT_ID_PREIMAGE_FROM_ADDRESS";
const contract = "SC_ADDRESS_TYPE_CONTRACT";
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const hex = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const count = value => Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
const enumName = value => typeof value === "string" && /^[A-Z][A-Z0-9_]{0,79}$/.test(value);
const xdr = value => typeof value === "string" && value.length >= 8 && value.length <= 256 &&
  /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value);
const exactFields = (row, fields) => Object.keys(row).length === fields.length &&
  fields.every(key => Object.hasOwn(row,key));

export function validateOperationHostFunctions(ledger, validAddress) {
  if (!Object.hasOwn(ledger,"transaction_operation_host_functions")) return;
  const map = ledger.transaction_operation_host_functions;
  const fail = () => { throw new Error("Invalid operation host functions in search index."); };
  const address = (value, pattern) => typeof value === "string" && pattern.test(value) && validAddress(value);
  const asset = value => object(value) && (
    (value.kind === "native" && exactFields(value,["kind"])) ||
    (value.kind === "credit" && exactFields(value,["kind","code_hex","issuer"]) &&
      typeof value.code_hex === "string" && /^(?:[0-9a-f]{8}|[0-9a-f]{24})$/.test(value.code_hex) &&
      address(value.issuer,/^G/)));
  if (!object(map)) fail();
  for (const [hash, vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) fail();
    for (let i = 0; i < vector.length; i++) {
      const row = vector[i];
      if (row === null) continue;
      if (types[i] !== "INVOKE_HOST_FUNCTION" || !object(row) ||
          !address(row.source,/^[GM]/) || !enumName(row.kind) ||
          !row.kind.startsWith("HOST_FUNCTION_TYPE_") || !count(row.authorization_count)) fail();
      const fields = ["source","kind","authorization_count"];
      if (row.kind === invoke) {
        fields.push("target","target_type","function_hex","argument_count");
        if (!enumName(row.target_type) || !row.target_type.startsWith("SC_ADDRESS_TYPE_") ||
            !(row.target_type === contract ? address(row.target,/^C/) : xdr(row.target)) ||
            typeof row.function_hex !== "string" || !/^(?:[0-9a-f]{2}){0,32}$/.test(row.function_hex) ||
            !count(row.argument_count)) fail();
        if (Object.hasOwn(row,"arguments")) {
          fields.push("arguments");
          if (!validInvocationArguments(row.arguments,row.argument_count,validAddress)) fail();
        }
      } else if (row.kind === upload) {
        fields.push("wasm_sha256","wasm_bytes");
        if (!hex(row.wasm_sha256) || !count(row.wasm_bytes)) fail();
      } else if (row.kind === create || row.kind === createV2) {
        fields.push("derived_contract","preimage_type","executable_type","constructor_argument_count");
        if (!address(row.derived_contract,/^C/) || !count(row.constructor_argument_count) ||
            (row.kind === create && row.constructor_argument_count !== 0)) fail();
        if (row.preimage_type === fromAsset) {
          fields.push("asset");
          if (!asset(row.asset)) fail();
        } else if (row.preimage_type === fromAddress) {
          fields.push("deployer_xdr","salt");
          if (!xdr(row.deployer_xdr) || !hex(row.salt)) fail();
        } else fail();
        if (row.executable_type === wasm) {
          fields.push("wasm_sha256");
          if (!hex(row.wasm_sha256)) fail();
        } else if (row.executable_type !== sac) fail();
      }
      if (!exactFields(row,fields)) fail();
    }
  }
}

export function hostFunctionName(value) {
  const bytes = value.match(/../g)?.map(byte => parseInt(byte,16)) ?? [];
  const name = String.fromCharCode(...bytes);
  return /^[A-Za-z0-9_]+$/.test(name) ? name : "0x" + value;
}

export function hostFunctionSummary(type, row) {
  if (type !== "INVOKE_HOST_FUNCTION") return "Not applicable";
  if (!row) return "Unavailable in this index — regenerate from XDR";
  const parts = [row.kind, "Source: " + row.source];
  if (row.kind === invoke) {
    parts.push("Target: " + row.target + (row.target_type === contract ? "" : " (" + row.target_type + " XDR)"),
      "Function: " + hostFunctionName(row.function_hex), "Arguments: " + row.argument_count);
    if (Object.hasOwn(row,"arguments")) parts.push(invocationArgumentSummary(row.argument_count,row.arguments));
  } else if (row.kind === upload) {
    parts.push("Submitted Wasm SHA-256: " + row.wasm_sha256, "Wasm bytes: " + row.wasm_bytes);
  } else if (row.kind === create || row.kind === createV2) {
    parts.push("Derived contract (Testnet): " + row.derived_contract, "Executable: " + row.executable_type);
    if (row.preimage_type === fromAsset) {
      parts.push("Asset: " + (row.asset.kind === "native" ? "XLM" :
        "code 0x" + row.asset.code_hex + ":" + row.asset.issuer));
    } else {
      parts.push("Deployer address XDR: " + row.deployer_xdr, "Salt: " + row.salt);
    }
    if (row.wasm_sha256) parts.push("Wasm SHA-256: " + row.wasm_sha256);
    parts.push("Constructor arguments: " + row.constructor_argument_count);
  } else {
    parts.push("Unrecognized host-function arm");
  }
  parts.push("Authorization entries: " + row.authorization_count);
  return parts.join("; ");
}
