import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

// api.js reads the page's token when it loads, so the page and fetch are stubbed first
const page = token => `<meta name="epiot-api-token" content="${token}">`;
globalThis.document = { querySelector: () => ({ content: "first" }) };
globalThis.DOMParser = class {
  parseFromString(html) { return { querySelector: () => ({ content: html.match(/content="([^"]*)"/)[1] }) }; }
};
const calls = [];
let expired = new Set();
globalThis.fetch = async (url, options = {}) => {
  calls.push({ url, options });
  if (url === "/") return { text: async () => page("second") };
  const token = options.headers["X-EPIOT-Token"];
  const stale = expired.has(token);
  return { status: stale ? 403 : 200, headers: new Map(stale ? [["X-EPIOT-Token-Expired", "1"]] : []) };
};
const source = readFileSync(new URL("../static/scripts/api.js", import.meta.url), "utf8");
const { apiFetch } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("requests carry the page's token next to their own headers", async () => {
  calls.length = 0;
  await apiFetch("/kpi/user", { method: "POST", headers: { "Content-Type": "application/json" } });
  assert.deepEqual(calls[0].options.headers, { "Content-Type": "application/json", "X-EPIOT-Token": "first" });
  assert.equal(calls[0].options.method, "POST");
});

test("an expired token is renewed once from the page, shared by simultaneous requests", async () => {
  calls.length = 0; expired = new Set(["first"]);
  const responses = await Promise.all([apiFetch("/stations/coverage"), apiFetch("/marker_icon")]);
  assert.deepEqual(responses.map(response => response.status), [200, 200]);
  assert.equal(calls.filter(call => call.url === "/").length, 1);
  assert.deepEqual(calls.filter(call => call.url !== "/").map(call => call.options.headers["X-EPIOT-Token"]),
                   ["first", "first", "second", "second"]);
});

test("a refusal that is not an expiry is returned without renewing", async () => {
  calls.length = 0; expired = new Set();
  globalThis.fetch = async (url) => { calls.push({ url }); return { status: 403, headers: new Map() }; };
  assert.equal((await apiFetch("/stations/all")).status, 403);
  assert.deepEqual(calls.map(call => call.url), ["/stations/all"]);
});
