const offerTypes = new Set(["MANAGE_SELL_OFFER", "MANAGE_BUY_OFFER", "CREATE_PASSIVE_SELL_OFFER"]);
const effects = ["Created", "Updated", "Deleted / no residual offer"];
const integer = value => typeof value === "string" && /^(0|-?[1-9][0-9]{0,18})$/.test(value) &&
  BigInt(value) >= -(1n << 63n) && BigInt(value) < (1n << 63n);
const ratio = value => Array.isArray(value) && value.length === 2 &&
  value.every(n => Number.isInteger(n) && n >= -2147483648 && n <= 2147483647);
const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
const keys = (value, expected) => object(value) && Object.keys(value).length === expected.length &&
  expected.every(key => Object.hasOwn(value, key));

export function validateOperationOffers(ledger, validAddress) {
  if (!Object.hasOwn(ledger, "transaction_operation_offers")) return;
  const invalid = () => { throw new Error("Invalid operation offer details in search index."); };
  const asset = value => {
    if (value === "XLM") return true;
    if (typeof value !== "string") return false;
    const match = /^(?:[A-Za-z0-9]{1,12}|hex:(?:[a-f0-9]{8}|[a-f0-9]{24})):(G[A-Z2-7]{55})$/.exec(value);
    return !!match && validAddress(match[1]);
  };
  const offer = value => keys(value, ["offer_id","selling","buying","amount_units","price"]) &&
    integer(value.offer_id) && asset(value.selling) && asset(value.buying) &&
    integer(value.amount_units) && ratio(value.price);
  const claim = value => {
    if (!object(value) || ![0,1,2].includes(value.kind) ||
        !asset(value.sold) || !asset(value.bought) ||
        !integer(value.sold_units) || !integer(value.bought_units)) return false;
    const common = ["kind","sold","sold_units","bought","bought_units"];
    if (value.kind === 2) return keys(value,[...common,"pool_id"]) &&
      typeof value.pool_id === "string" && /^[a-f0-9]{64}$/.test(value.pool_id);
    return keys(value,[...common,"seller","offer_id"]) &&
      typeof value.seller === "string" && value.seller.startsWith("G") &&
      validAddress(value.seller) && integer(value.offer_id);
  };
  const map = ledger.transaction_operation_offers;
  if (!object(map)) invalid();
  for (const [hash, vector] of Object.entries(map)) {
    const types = ledger.transaction_operations?.[hash];
    if (!Array.isArray(types) || !Array.isArray(vector) || vector.length !== types.length) invalid();
    for (const [i, value] of vector.entries()) {
      if (!offerTypes.has(types[i])) {
        if (value !== null) invalid();
        continue;
      }
      if (!keys(value,["offer_id","selling","buying","amount_units","price","result"])) invalid();
      const {result, ...intent} = value;
      if (!offer(intent) || (types[i] === "CREATE_PASSIVE_SELL_OFFER" && intent.offer_id !== "0")) invalid();
      if (result === null) continue;
      if (!keys(result,["code","effect","remaining","claims","committed"]) ||
          typeof result.code !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(result.code) ||
          typeof result.committed !== "boolean") invalid();
      if (result.effect === null) {
        if (result.remaining !== null || result.claims !== null || result.committed) invalid();
      } else if (![0,1,2].includes(result.effect) ||
          (result.effect === 2 ? result.remaining !== null : !offer(result.remaining)) ||
          !Array.isArray(result.claims) || !result.claims.every(claim)) invalid();
    }
  }
}

export function offerClaimSummary(claim) {
  const party = claim.kind === 2 ? "Pool " + claim.pool_id :
    "Seller " + claim.seller + " offer " + claim.offer_id;
  return party + " sold " + claim.sold_units + " base units of " + claim.sold +
    " and bought " + claim.bought_units + " base units of " + claim.bought;
}

export function offerSummary(type, detail, includeClaims = true) {
  if (!offerTypes.has(type)) return "Not applicable";
  if (detail === null || detail === undefined) return "Unavailable — regenerate from XDR";
  const intent = detail.offer_id === "0" ? "Create request" :
    detail.amount_units === "0" ? "Delete request" : "Modify request";
  const side = type === "MANAGE_BUY_OFFER" ? detail.buying : detail.selling;
  const ratioText = price => price.join("/");
  const parts = [intent + " · submitted ID " + detail.offer_id,
    "Selling " + detail.selling + " / buying " + detail.buying,
    "Submitted " + detail.amount_units + " base units of " + side + " · price " + ratioText(detail.price)];
  const result = detail.result;
  if (result === null) return [...parts,"Recorded result unavailable"].join(" · ");
  parts.push(result.code);
  if (result.effect === null) return [...parts,"No successful offer result; trade claims unavailable"].join(" · ");
  parts.push((result.committed ? "Recorded: " : "Rolled back: ") + effects[result.effect]);
  if (result.remaining) {
    const rest = result.remaining;
    parts.push("Residual offer " + rest.offer_id + ": " + rest.amount_units +
      " base units of " + rest.selling + " for " + rest.buying + " · price " + ratioText(rest.price));
  }
  parts.push(result.claims.length + " recorded claim(s)");
  if (includeClaims) {
    for (const claim of result.claims) parts.push(offerClaimSummary(claim));
  }
  return parts.join(" · ");
}
