import {ledgerDetailHref} from "./ledger/ledger-reference.mjs";
import {transactionDetailHref} from "./transaction/transaction-reference.mjs";
import {accountDetailHref} from "./account/account-reference.mjs";
import {contractDetailHref} from "./contract/contract-reference.mjs";
import {historicalDownload, shareDownload} from "./downloads.mjs";

// Only normalize unambiguous, reset-qualified identities. Unknown fields,
// duplicate keys, and malformed escapes must not redirect to another record.
function fields(source, names) {
  if (!source.startsWith("#") && !source.startsWith("?")) return null;
  const text = source.slice(1);
  if (!text) return null;
  // URLSearchParams tolerates invalid percent sequences; permanent identifiers
  // must not acquire a different meaning by silently replacing bad escapes.
  if (/%(?![0-9a-f]{2})/i.test(text)) return null;
  const params = new URLSearchParams(text);
  if (params.size !== names.length || names.some(name => params.getAll(name).length !== 1)) return null;
  return Object.fromEntries(names.map(name => [name, params.get(name)]));
}

function canonicalDetail(fragment, kind) {
  const names = kind === "transaction" ? ["reset", "ledger", "hash"] :
    kind === "ledger" ? ["reset", "ledger"] :
    kind === "account" ? ["reset", "account"] : ["reset", "contract"];
  const values = fields(fragment, names);
  if (!values) return null;
  const {reset, ledger, hash, account, contract} = values;
  try {
    if (kind === "ledger" || kind === "transaction") {
      if (!/^[0-9]+$/.test(ledger) || Number(ledger) > 4294967295) return null;
      return kind === "ledger" ? ledgerDetailHref(reset, Number(ledger)) :
        transactionDetailHref(reset, Number(ledger), hash);
    }
    if (kind === "account") return accountDetailHref(reset, account);
    return contractDetailHref(reset, contract);
  } catch {
    return null;
  }
}

/** Return a canonical same-origin URL, or null when no safe redirect applies. */
export function canonicalArchiveUrl(value) {
  const url = new URL(value);
  const page = url.pathname.slice(url.pathname.lastIndexOf("/") + 1);
  const kind = { "ledger.html":"ledger", "transaction.html":"transaction",
    "account.html":"account", "contract.html":"contract" }[page];
  if (kind) {
    if (url.search || !url.hash) return null;
    const href = canonicalDetail(url.hash, kind);
    if (!href) return null;
    const target = new URL(href, url);
    return target.href === url.href ? null : target.href;
  }
  if (page !== "downloads.html" || url.hash || !url.search) return null;
  const values = fields(url.search, ["reset", "key"]);
  if (!values) return null;
  try {
    historicalDownload(values.reset, values.key);
    const target = shareDownload(url.href, values.reset, values.key);
    return target === url.href ? null : target;
  } catch {
    return null;
  }
}

/** Replace only the URL, retaining the current document and local index state. */
export function redirectCanonicalArchiveUrl(current = location, browserHistory = history) {
  const canonical = canonicalArchiveUrl(current.href);
  if (canonical) browserHistory.replaceState(browserHistory.state, "", canonical);
  return canonical;
}
