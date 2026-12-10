import {parseQuery} from "./search/search.mjs";

// A fragment keeps the query in the browser rather than sending it to the hosting server.
export function searchTarget(value) {
  const parsed = parseQuery(value);
  return "search.html#" + new URLSearchParams({q: String(parsed.sequence ?? parsed.hash ?? parsed.address)});
}

export function queryFromFragment(fragment) {
  const params = new URLSearchParams(fragment.replace(/^#/, ""));
  if (!params.has("q")) return "";
  const parsed = parseQuery(params.get("q"));
  return String(parsed.sequence ?? parsed.hash ?? parsed.address);
}

if (typeof document !== "undefined") {
  for (const form of document.querySelectorAll("[data-global-search]")) {
    form.addEventListener("submit", event => {
      event.preventDefault();
      const status = form.querySelector('[role="status"]');
      try {
        location.assign(searchTarget(form.querySelector("input").value));
      } catch (error) {
        status.textContent = error.message;
      }
    });
  }
}
