// Version the verifier method separately from the report format. Bump the
// algorithm revision when its verification semantics change.
export function verificationProvenance(runtime = globalThis.navigator) {
  // Browser versions are self-reported and may be reduced or unavailable.
  // Do not retain the full user agent, device details, or request high-entropy hints.
  const brands = runtime?.userAgentData?.brands;
  const browser = Array.isArray(brands) ? brands.filter(entry =>
    typeof entry.brand === "string" && typeof entry.version === "string")
    .map(({brand, version}) => ({brand, version})) : null;
  return {
    algorithm:"sha256-manifest-byte-integrity-v1",
    verifier:"stellar-testnet-archive-browser",
    verifier_version:"1",
    software_versions:{web_crypto:null, browser_reported:browser?.length ? browser : null}
  };
}
