import {createCitationView} from "../research-citation.mjs";
import {appendPermanentRecordLink} from "../permanent-record-link.mjs";
import {assetDetailHref,parseAssetDetail,assetIdentity} from "./asset-reference.mjs";
import {accountDetailHref} from "../account/account-reference.mjs";
import {contractDetailHref} from "../contract/contract-reference.mjs";

const el = id => document.getElementById(id);
const form = el("asset-detail-form"), reset = el("asset-reset"), type = el("asset-type");
const code = el("asset-code"), issuer = el("asset-issuer"), id = el("asset-id");
const title = el("asset-title"), status = el("asset-status"), detail = el("asset-detail");
const fields = el("asset-fields");
const citation = createCitationView(title.parentElement);

function updateFields() {
  const credit = type.value === "credit";
  const identified = type.value === "pool" || type.value === "contract";
  el("asset-credit-fields").hidden = !credit;
  el("asset-id-fields").hidden = !identified;
  code.disabled = issuer.disabled = !credit;
  code.required = issuer.required = credit;
  id.disabled = !identified;
  id.required = identified;
  el("asset-id-label").textContent = type.value === "pool" ? "Liquidity-pool ID (64 lowercase hex digits)" : "Stellar C contract address";
}

function clear() {
  citation.clear();
  el("permanent-record-link").replaceChildren();
  title.textContent = "Asset details";
  status.textContent = "";
  detail.hidden = true;
  fields.replaceChildren();
}

function renderReference() {
  clear();
  if (!location.hash) {
    form.reset();
    updateFields();
    status.textContent = "Select an asset type and Testnet reset date.";
    return;
  }
  try {
    const reference = parseAssetDetail(location.hash);
    citation.show("asset", reference);
    reset.value = reference.reset;
    type.value = reference.type;
    code.value = reference.code;
    issuer.value = reference.issuer;
    id.value = reference.id;
    updateFields();
    appendPermanentRecordLink(el("permanent-record-link"), assetDetailHref(reference));
    const identity = assetIdentity(reference);
    title.textContent = identity.label + " · Reset " + identity.reset;
    for (const [label,value,href] of [
      ["Testnet reset",identity.reset],
      ["Asset type",identity.type],
      ["Asset code",identity.code],
      ["Issuer",identity.issuer,identity.issuer ? accountDetailHref(reference.reset,identity.issuer) : null],
      ["Pool or contract identifier",identity.id,reference.type === "contract" ? contractDetailHref(reference.reset,identity.id) : null]
    ]) {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label;
      if (href) {
        const link = document.createElement("a");
        link.href = href;
        link.textContent = value;
        dd.append(link);
      } else dd.textContent = value ?? "Not applicable";
      fields.append(dt,dd);
    }
    detail.hidden = false;
    status.textContent = "Asset identity selected. Historical activity is unavailable; this is not proof of existence or a zero-result search.";
  } catch (error) {
    form.reset();
    updateFields();
    status.textContent = error.message;
  }
}

type.addEventListener("change",() => { clear(); updateFields(); });
for (const field of [reset,code,issuer,id]) field.addEventListener("input",clear);
form.addEventListener("submit",event => {
  event.preventDefault();
  clear();
  try {
    const href = assetDetailHref({reset:reset.value,type:type.value,
      code:code.disabled ? "" : code.value.trim(),issuer:issuer.disabled ? "" : issuer.value.trim(),
      id:id.disabled ? "" : id.value.trim()});
    const fragment = href.slice(href.indexOf("#"));
    if (location.hash !== fragment) history.pushState(null,"",fragment);
    renderReference();
  } catch (error) { status.textContent = error.message; }
});
document.querySelector('.skip-link[href="#main-content"]').addEventListener("click",event => {
  event.preventDefault();
  el("main-content").focus();
  el("main-content").scrollIntoView();
});
window.addEventListener("hashchange",() => {
  renderReference();
  title.tabIndex = -1;
  title.focus();
});
renderReference();
form.querySelector('button[type="submit"]').disabled = false;
