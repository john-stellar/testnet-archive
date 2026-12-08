// Permanent references identify the reset-qualified record, never a selected
// index, transient search filter, or a particular unverified observation.
export function permanentRecordUrl(page, href) {
  const base = new URL(page);
  if (typeof href !== "string" || !/^[a-z][a-z-]*\.html#reset=/.test(href)) {
    throw new Error("Invalid permanent record reference.");
  }
  const result = new URL(href, base);
  if (result.origin !== base.origin) {
    throw new Error("Invalid permanent record reference.");
  }
  return result.href;
}

export function appendPermanentRecordLink(host, href, {
  doc = host.ownerDocument,
  page = globalThis.location?.href,
  copy = value => globalThis.navigator.clipboard.writeText(value)
} = {}) {
  const url = permanentRecordUrl(page, href);
  const controls = doc.createElement("div");
  controls.className = "record-actions";
  const button = doc.createElement("button");
  button.type = "button";
  button.textContent = "Copy permanent link";
  const link = doc.createElement("a");
  link.href = url;
  link.textContent = "Open permanent link";
  const status = doc.createElement("span");
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  button.addEventListener("click", async () => {
    try {
      await copy(url);
      status.textContent = "Permanent link copied.";
    } catch {
      status.textContent = "Could not copy automatically. Open the permanent link to copy its address.";
    }
  });
  controls.append(button, link, status);
  host.append(controls);
  return {button, link, status};
}
