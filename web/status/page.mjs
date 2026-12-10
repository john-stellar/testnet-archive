import {displayObservation, showObservation} from "./observation.mjs";

const status = document.getElementById("service-observation");
const rows = document.querySelectorAll("[data-service]");

void showObservation(result => {
  const view = displayObservation(result);
  for (const row of rows) row.textContent = view.services[row.dataset.service];
  status.textContent = view.message;
});
