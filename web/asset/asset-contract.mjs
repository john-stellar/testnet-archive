import {parseQuery} from "../search/search.mjs";
import {contractDetailHref} from "../contract/contract-reference.mjs";

const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const encoder = new TextEncoder();
const digest = bytes => crypto.subtle.digest("SHA-256", bytes).then(value => new Uint8Array(value));

function issuerBytes(issuer) {
  if (typeof issuer !== "string" || !issuer.startsWith("G") ||
      parseQuery(issuer).address !== issuer) throw new Error("Enter a valid Stellar G issuer address.");
  const bytes = [];
  let buffer = 0, bits = 0;
  for (const char of issuer) {
    buffer = (buffer << 5) | alphabet.indexOf(char);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((buffer >> bits) & 255);
    }
  }
  return Uint8Array.from(bytes.slice(1,33));
}

function contractStrKey(hash) {
  const bytes = Uint8Array.of(16,...hash,0,0);
  let crc = 0;
  for (const byte of bytes.slice(0,-2)) {
    crc ^= byte << 8;
    for (let bit = 0; bit < 8; bit++) {
      crc = ((crc << 1) ^ (crc & 0x8000 ? 0x1021 : 0)) & 0xffff;
    }
  }
  bytes[33] = crc & 255;
  bytes[34] = crc >> 8;
  let buffer = 0, bits = 0, result = "";
  for (const byte of bytes) {
    buffer = (buffer << 8) | byte;
    bits += 8;
    while (bits >= 5) {
      bits -= 5;
      result += alphabet[(buffer >> bits) & 31];
    }
  }
  return result;
}

// HashIDPreimage::CONTRACT_ID = 8, then network ID, then FROM_ASSET = 1.
// The reset qualifies historical lookup, not the network-specific address.
export async function assetContractAddress(kind, code = "", issuer = "") {
  let asset;
  if (kind === "native" && code === "" && issuer === "") {
    asset = new Uint8Array(4);
  } else if (kind === "credit" && typeof code === "string" && /^[A-Za-z0-9]{1,12}$/.test(code) &&
      code.trim() === code) {
    const width = code.length <= 4 ? 4 : 12;
    asset = new Uint8Array(4 + width + 4 + 32);
    asset[3] = width === 4 ? 1 : 2;
    asset.set(encoder.encode(code),4);
    // AccountID has a zero PUBLIC_KEY_TYPE_ED25519 discriminant.
    asset.set(issuerBytes(issuer),8 + width);
  } else {
    throw new Error("Select XLM or an issued asset with a 1–12 character alphanumeric code.");
  }
  const network = await digest(encoder.encode("Test SDF Network ; September 2015"));
  const hash = await digest(Uint8Array.of(0,0,0,8,...network,0,0,0,1,...asset));
  return contractStrKey(hash);
}

export async function assetContractReference(reset, kind, code = "", issuer = "") {
  const contract = await assetContractAddress(kind,code,issuer);
  return {contract, href:contractDetailHref(reset,contract)};
}
