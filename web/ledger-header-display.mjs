// Index observations are untrusted display data, not cryptographic evidence.
export function validateLedgerHeader(header, sequence) {
  const invalid = () => new Error("Invalid decoded ledger header or XDR in search index.");
  if (!header || typeof header !== "object" || Array.isArray(header) ||
      typeof header.decoded !== "string" || typeof header.xdr !== "string") throw invalid();
  try {
    const decoded = JSON.parse(header.decoded);
    if (!decoded || decoded.ledger_seq?.uint32 !== String(sequence)) throw invalid();
    const bytes = atob(header.xdr);
    if (!bytes.length || bytes.length % 4 || btoa(bytes) !== header.xdr) throw invalid();
  } catch {
    throw invalid();
  }
}

// Compare the indexed binary header with its recorded hash, not an independent pin.
export async function verifyLedgerHeaderHash(header, ledgerHash, crypto = globalThis.crypto) {
  if (!header?.xdr || !ledgerHash) return "Unavailable — header XDR or recorded ledger hash missing";
  if (!crypto?.subtle) return "Unavailable — browser SHA-256 support required";
  try {
    const bytes = Uint8Array.from(atob(header.xdr), character => character.charCodeAt(0));
    if (!bytes.length || bytes.length % 4 || btoa(atob(header.xdr)) !== header.xdr ||
        !/^[0-9a-f]{64}$/i.test(ledgerHash) || ledgerHash.length !== 64) {
      return "Unavailable — invalid header bytes or recorded hash";
    }
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const actual = Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
    return actual === ledgerHash.toLowerCase()
      ? "Match — SHA-256 of indexed header bytes equals the recorded ledger hash"
      : "Mismatch — SHA-256 of indexed header bytes differs from the recorded ledger hash";
  } catch {
    return "Unavailable — unable to calculate header SHA-256";
  }
}

export function appendLedgerHeader(parent, header, ledgerHash) {
  const doc = parent.ownerDocument;
  function append(tag, value) {
    const node = doc.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }
  append("h3", "Ledger header hash verification");
  const result = append("p", "Checking indexed header SHA-256…");
  result.setAttribute("role", "status");
  // Each result belongs to its own observation; navigation detaches obsolete nodes.
  void verifyLedgerHeaderHash(header, ledgerHash).then(value => { result.textContent = value; });
  append("p", "This comparison checks internal consistency only, not XDR decoding, chain continuity, or consensus authenticity.");
  append("h3", "Decoded ledger header");
  if (!header) {
    append("p", "Unavailable in this index — regenerate from XDR");
    append("h3", "Original ledger header XDR (Base64)");
    append("p", "Unavailable in this index — regenerate from XDR");
    return;
  }
  append("pre", header.decoded).className = "ledger-header-data";
  append("h3", "Original ledger header XDR (Base64)");
  append("pre", header.xdr).className = "ledger-header-data";
}
