import {assetContractReference} from "./asset-contract.mjs";

const form = document.getElementById("asset-contract-form");
const kind = document.getElementById("asset-contract-kind");
const code = document.getElementById("asset-contract-code");
const issuer = document.getElementById("asset-contract-issuer");
const reset = document.getElementById("asset-contract-reset");
const status = document.getElementById("asset-contract-status");
const link = document.getElementById("asset-contract-link");
let generation = 0;

function clear() {
  generation++;
  link.hidden = true;
  link.removeAttribute("href");
  link.textContent = "";
  status.textContent = "";
  code.disabled = issuer.disabled = kind.value === "native";
  code.required = issuer.required = !code.disabled;
}

form.addEventListener("input",clear);
form.addEventListener("submit",async event => {
  event.preventDefault();
  clear();
  const current = generation;
  try {
    const reference = await assetContractReference(reset.value,kind.value,
      code.disabled ? "" : code.value,issuer.disabled ? "" : issuer.value);
    if (current !== generation) return;
    link.href = reference.href;
    link.textContent = reference.contract;
    link.hidden = false;
    status.textContent = "Derived address — not proof of deployment in this reset.";
  } catch (error) {
    if (current === generation) status.textContent = error.message;
  }
});
clear();
