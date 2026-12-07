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

export function appendLedgerHeader(parent, header) {
  const doc = parent.ownerDocument;
  function append(tag, value) {
    const node = doc.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }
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
