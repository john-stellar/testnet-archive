import {MAX_ARTIFACT, sha256} from "./manifest.mjs";

const HASH = /^[0-9a-f]{64}$/i;
const UNCHECKED = "Not checked — supply the original artifact and an independent SHA-256.";

export async function checkIndependentArtifact(file, pin, recordedDigest, hash = sha256) {
  if (typeof pin !== "string" || !HASH.test(pin)) {
    throw new Error("Supply an independently obtained SHA-256 of 64 hexadecimal characters.");
  }
  if (typeof recordedDigest !== "string" || !HASH.test(recordedDigest)) {
    throw new Error("Invalid recorded artifact SHA-256.");
  }
  if (!file || !Number.isSafeInteger(file.size) || file.size <= 0 || file.size > MAX_ARTIFACT) {
    throw new Error("Select a nonempty original artifact of at most 128 MiB; use the Python CLI for larger files.");
  }
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Artifact changed while reading.");
  const actual = await hash(bytes);
  const pinMatches = actual === pin.toLowerCase();
  const indexMatches = actual === recordedDigest.toLowerCase();
  return {actual, pinMatches, indexMatches};
}

// A local, observation-specific check; neither the index nor the user's pin is
// authenticated here. Do not promote a byte match into a ledger/XDR claim.
export function appendIndependentArtifactCheck(parent, observation, reset) {
  const doc = parent.ownerDocument;
  const make = (tag, value = "") => {
    const node = doc.createElement(tag);
    node.textContent = value;
    return node;
  };
  const panel = make("div");
  panel.className = "result";
  panel.append(make("h3", "Independent artifact digest verification"));
  const hint = make("p", "Use a SHA-256 retained independently for the exact source and reset shown here. Do not copy the digest from this index or the selected file. Only original compressed bytes are checked; index contents, manifest metadata, and consensus authenticity are not verified.");
  hint.className = "hint";
  panel.append(hint, make("p", "Reset: " + reset + " · Source: " + observation.source));
  const form = make("form");
  const fieldset = make("fieldset");
  const artifactLabel = make("label", "Original compressed artifact");
  const artifact = make("input");
  artifact.type = "file";
  artifact.required = true;
  artifactLabel.append(artifact);
  const pinLabel = make("label", "Independent artifact SHA-256");
  const pin = make("input");
  pin.type = "text";
  pin.required = true;
  pin.autocomplete = "off";
  pin.spellcheck = false;
  pin.maxLength = 64;
  pinLabel.append(pin);
  const submit = make("button", "Check independent artifact digest");
  submit.type = "submit";
  fieldset.append(artifactLabel, pinLabel, submit);
  form.append(fieldset);
  const status = make("p", UNCHECKED);
  status.className = "status";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  panel.append(form, status);
  parent.append(panel);
  let generation = 0;
  const clear = () => {
    generation++;
    status.textContent = UNCHECKED;
  };
  artifact.addEventListener("change", clear);
  pin.addEventListener("input", clear);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (fieldset.disabled) return;
    const request = ++generation;
    fieldset.disabled = true;
    status.textContent = "Checking original artifact bytes…";
    try {
      const result = await checkIndependentArtifact(artifact.files[0], pin.value.trim(), observation.digest);
      if (request !== generation) return;
      const verdict = result.pinMatches && result.indexMatches
        ? "Matched — original artifact SHA-256 matches the supplied independent pin and recorded index digest."
        : "Mismatch — " + (result.pinMatches ? "supplied pin matches" : "supplied pin differs")
          + "; " + (result.indexMatches ? "recorded index digest matches." : "recorded index digest differs.");
      status.textContent = verdict + " Computed SHA-256: " + result.actual;
    } catch (error) {
      if (request === generation) status.textContent = "Not verified — " + error.message;
    } finally {
      fieldset.disabled = false;
    }
  });
}
