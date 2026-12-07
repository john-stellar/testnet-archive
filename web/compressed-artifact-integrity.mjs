import {MAX_ARTIFACT, sha256} from "./manifest.mjs";

export const NOT_CHECKED = "Not checked — select the compressed artifact";

/** Compare the selected bytes with the digest recorded in this index observation. */
export async function checkCompressedArtifact(file, expectedDigest) {
  if (typeof expectedDigest !== "string" || !/^[0-9a-f]{64}$/i.test(expectedDigest)
      || expectedDigest.length !== 64) throw new Error("Invalid recorded SHA-256.");
  if (!file || !Number.isSafeInteger(file.size) || file.size < 0) {
    throw new Error("Select a compressed artifact.");
  }
  if (file.size > MAX_ARTIFACT) {
    throw new Error("Artifact exceeds the 128 MiB browser limit. Use the Python CLI.");
  }
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size) throw new Error("Artifact changed while reading.");
  const digest = await sha256(bytes);
  return digest === expectedDigest.toLowerCase();
}

// Each observation has its own picker and status; do not reuse a result from
// another reset or artifact digest. A changed selection invalidates an in-flight check.
export function appendCompressedArtifactCheck(section, expectedDigest) {
  const doc = section.ownerDocument;
  const group = doc.createElement("div");
  const heading = doc.createElement("h3");
  heading.textContent = "Compressed artifact integrity";
  const label = doc.createElement("label");
  label.textContent = "Select local compressed artifact";
  const input = doc.createElement("input");
  input.type = "file";
  input.accept = ".zst,.zstd";
  label.append(input);
  const hint = doc.createElement("p");
  hint.className = "hint";
  hint.textContent = "Checks selected bytes against this index's recorded SHA-256 only. Files stay in your browser. This does not verify decompression, index contents, independent pins, or consensus authenticity.";
  const status = doc.createElement("p");
  status.className = "status";
  status.setAttribute("role", "status");
  status.textContent = NOT_CHECKED;
  let selection = 0;
  input.addEventListener("change", async () => {
    const current = ++selection;
    const file = input.files[0];
    if (!file) {
      status.textContent = NOT_CHECKED;
      return;
    }
    status.textContent = "Checking compressed artifact SHA-256…";
    try {
      const matches = await checkCompressedArtifact(file, expectedDigest);
      if (current !== selection) return;
      status.textContent = matches
        ? "SHA-256 matches recorded digest — index unpinned"
        : "Verification failed — SHA-256 differs from recorded digest";
    } catch (error) {
      if (current === selection) status.textContent = "Not verified — " + error.message;
    }
  });
  group.append(heading, label, hint, status);
  section.append(group);
}
