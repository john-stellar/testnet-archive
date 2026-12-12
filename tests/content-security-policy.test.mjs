import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync, readdirSync} from "node:fs";

const web = new URL("../web/", import.meta.url);
const read = url => readFileSync(url, "utf8");
const directives = policy => {
  const parsed = new Map();
  for (const directive of policy.split(";").map(part => part.trim()).filter(Boolean)) {
    const [name, ...values] = directive.split(/\s+/);
    assert.ok(!parsed.has(name), "duplicate CSP directive: " + name);
    parsed.set(name, values);
  }
  return parsed;
};

const s3 = "https://aws-public-blockchain.s3.amazonaws.com";

test("both supported Vercel project layouts send the same CSP and host-only HSTS headers", () => {
  const root = JSON.parse(read(new URL("../vercel.json", import.meta.url)));
  const site = JSON.parse(read(new URL("vercel.json", web)));
  assert.deepEqual(root, site);
  assert.equal(root.headers.length, 1);
  assert.equal(root.headers[0].source, "/:path*");
  const headers = root.headers[0].headers;
  assert.equal(headers.length, 2);
  const csp = headers.find(header => header.key === "Content-Security-Policy");
  assert.ok(csp);
  const hsts = headers.find(header => header.key === "Strict-Transport-Security");
  assert.deepEqual(hsts, {key: "Strict-Transport-Security", value: "max-age=31536000"});
  assert.deepEqual(directives(csp.value), new Map([
    ["default-src", ["'none'"]],
    ["script-src", ["'self'"]],
    ["style-src", ["'self'"]],
    ["connect-src", ["'self'", s3]],
    ["img-src", ["'self'", "data:"]],
    ["object-src", ["'none'"]],
    ["base-uri", ["'none'"]],
    ["form-action", ["'none'"]],
    ["frame-ancestors", ["'none'"]],
  ]));
});

test("every explorer page retains its narrower network policy before loading resources", () => {
  const hosted = new Set(["index.html", "coverage.html", "resets.html", "status.html", "contracts.html", "contract.html", "search.html"]);
  const pages = readdirSync(web).filter(name => name.endsWith(".html"));
  assert.ok(pages.includes("local.html") && pages.includes("downloads.html"));
  for (const name of pages) {
    const html = read(new URL(name, web));
    const matches = [...html.matchAll(/<meta http-equiv="Content-Security-Policy" content="([^"]+)">/gi)];
    assert.equal(matches.length, 1, name);
    const [match] = matches;
    const firstResource = html.search(/<(?:script|link)\b/i);
    assert.ok(firstResource < 0 || match.index < firstResource, name);
    const policy = directives(match[1]);
    for (const key of ["default-src", "base-uri", "form-action"]) {
      assert.deepEqual(policy.get(key), ["'none'"], name + ": " + key);
    }
    for (const key of ["script-src", "style-src"]) {
      assert.deepEqual(policy.get(key), ["'self'"], name + ": " + key);
    }
    assert.deepEqual(policy.get("connect-src"),
      hosted.has(name) ? ["'self'"] : name === "downloads.html" ? [s3] : ["'none'"], name);
    assert.deepEqual(policy.get("img-src") ?? ["'none'"],
      name === "local.html" ? ["'self'", "data:"] : ["'none'"], name);
    assert.deepEqual(policy.get("object-src") ?? policy.get("default-src"), ["'none'"], name);
    assert.ok(!policy.has("frame-ancestors"), "frame-ancestors requires an HTTP header");
  }
});
