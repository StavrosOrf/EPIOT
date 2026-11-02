// The server answers API requests only from this page: each one carries the
// token rendered into it (backend/api_guard.py). A page left open past the
// token's lifetime renews it once from a fresh copy of the page.
const TOKEN_HEADER = "X-EPIOT-Token";
const META = 'meta[name="epiot-api-token"]';

let token = globalThis.document?.querySelector(META)?.content ?? "";
let renewal = null;

function renewToken() {
  // Requests that expire together share one renewal
  renewal ??= fetch("/", { cache: "no-store" })
    .then((page) => page.text())
    .then((html) => {
      token = new DOMParser().parseFromString(html, "text/html").querySelector(META)?.content ?? token;
    })
    .finally(() => { renewal = null; });
  return renewal;
}

export async function apiFetch(url, options = {}) {
  const send = () => fetch(url, { ...options, headers: { ...options.headers, [TOKEN_HEADER]: token } });
  const response = await send();
  if (response.status !== 403 || !response.headers.has("X-EPIOT-Token-Expired")) return response;
  await renewToken();
  return send();
}
