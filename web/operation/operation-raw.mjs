import {decodeOperationType} from "../classic-operation-types.mjs";
import {validXdr} from "../transaction/transaction-xdr.mjs";

// Read only the fixed Operation prefix: optional MuxedAccount, then the
// signed OperationType discriminator. Never guess a future union arm's layout.
function encodedType(value) {
  if (!validXdr(value)) return null;
  const prefix = atob(value.slice(0,72));
  const word = offset => offset + 4 <= prefix.length ?
    (prefix.charCodeAt(offset) << 24) | (prefix.charCodeAt(offset + 1) << 16) |
    (prefix.charCodeAt(offset + 2) << 8) | prefix.charCodeAt(offset + 3) : null;
  const present = word(0);
  if (present === 0) return word(4);
  if (present !== 1) return null;
  const accountType = word(4);
  if (accountType === 0) return word(40);
  if (accountType === 256) return word(48);
  return null;
}

export function validateRawOperations(ledger) {
  if (!Object.hasOwn(ledger,"transaction_operation_raw")) return;
  const fail = () => { throw new Error("Invalid raw operation XDR in search index."); };
  const map = ledger.transaction_operation_raw;
  if (!map || typeof map !== "object" || Array.isArray(map)) fail();
  for (const [hash,vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) fail();
    for (const [i,row] of vector.entries()) {
      if (row === null) continue;
      if (!row || typeof row !== "object" || Array.isArray(row) ||
          Object.keys(row).length !== 2 || !Object.hasOwn(row,"type_code") ||
          !Object.hasOwn(row,"operation_xdr") || !Number.isInteger(row.type_code) ||
          row.type_code < -0x80000000 || row.type_code > 0x7fffffff ||
          encodedType(row.operation_xdr) !== row.type_code) fail();
      const known = decodeOperationType(types[i]).code;
      if (known !== null && known !== row.type_code) fail();
    }
  }
}

export function rawOperationDetails(type,row) {
  if (row) return {label:"Raw operation XDR (Base64) · type #" + row.type_code,
    xdr:row.operation_xdr};
  if (decodeOperationType(type).family === "unknown") {
    return {label:"Raw operation XDR unavailable — regenerate from XDR",xdr:null};
  }
  return null;
}
