import {parseArtifactDetail, artifactObservations} from "./artifact-reference.mjs";
import {readIndex, MAX_TOTAL_BYTES} from "../search/search.mjs";
import {appendCompressedArtifactCheck} from "../compressed-artifact-integrity.mjs";
import {appendIndependentArtifactCheck} from "../independent-artifact.mjs";
import {restoreFormFocus} from "../accessibility.mjs";

const title = document.getElementById("artifact-title");
const form = document.getElementById("artifact-detail-form");
const input = document.getElementById("artifact-indexes");
const status = document.getElementById("artifact-status");
const observations = document.getElementById("artifact-observations");
let indexes = null;
let loading = false;

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function render() {
  observations.replaceChildren();
  title.textContent = "Artifact details";
  let reference;
  try {
    reference = parseArtifactDetail(location.hash);
  } catch (error) {
    status.textContent = error.message;
    return;
  }
  const {reset, digest} = reference;
  title.textContent = "SHA-256 " + digest + " · Reset " + reset;
  if (loading) {
    status.textContent = "Reading local indexes…";
    return;
  }
  if (!indexes) {
    status.textContent = "Select local search indexes to inspect recorded artifact observations.";
    return;
  }
  const matches = artifactObservations(indexes, reset, digest);
  if (!matches.length) {
    status.textContent = "Artifact digest not found in selected indexes for reset " + reset +
      ". This does not establish that the artifact is missing from the archive.";
    return;
  }
  for (const [position, observation] of matches.entries()) {
    const section = element("section", "");
    section.className = "result";
    section.append(element("h2", "Index observation " + (position + 1)));
    const metadata = element("dl", "");
    const entries = [
      ["Reset date", reset],
      ["Recorded artifact SHA-256", digest],
      ["Source URI (unverified observation)", observation.source],
      ["Recorded manifest SHA-256", observation.manifestDigest ??
        "Unavailable — regenerate this index"],
      ["Collection timestamp (UTC)", observation.capturedAt ?? "Unavailable in this index"],
      ["Indexed ledger range", observation.first + "–" + observation.last],
      ["Cryptographic verification", "Not checked — index only"]
    ];
    for (const [label, value] of entries) {
      metadata.append(element("dt", label), element("dd", value));
    }
    section.append(metadata);
    appendCompressedArtifactCheck(section, digest);
    appendIndependentArtifactCheck(section,
      {source:observation.source, digest}, reset);
    observations.append(section);
  }
  status.textContent = matches.length +
    " matching index observation(s). No retained bytes or consensus authenticity are implied.";
}

input.addEventListener("change", () => {
  indexes = null;
  render();
});
document.querySelector('.skip-link[href="#main-content"]').addEventListener("click", event => {
  event.preventDefault();
  const main = document.getElementById("main-content");
  main.focus();
  main.scrollIntoView();
});
window.addEventListener("hashchange", () => {
  render();
  title.tabIndex = -1;
  title.focus();
});
form.addEventListener("submit", async event => {
  event.preventDefault();
  if (loading) return;
  const previousFocus = document.activeElement;
  const fieldset = form.querySelector("fieldset");
  indexes = null;
  loading = true;
  fieldset.disabled = true;
  render();
  try {
    parseArtifactDetail(location.hash);
    const files = Array.from(input.files);
    if (!files.length || files.length > 100 ||
        files.reduce((total, file) => total + file.size, 0) > MAX_TOTAL_BYTES) {
      throw new Error("Select 1–100 search indexes totaling at most 128 MiB.");
    }
    const loaded = [];
    for (const file of files) {
      try { loaded.push(await readIndex(file)); }
      catch (error) { throw new Error(file.name + ": " + error.message); }
    }
    indexes = loaded;
    loading = false;
    render();
  } catch (error) {
    status.textContent = error.message || "Unable to load artifact observations.";
  } finally {
    loading = false;
    fieldset.disabled = false;
    restoreFormFocus(previousFocus, form);
  }
});
render();
