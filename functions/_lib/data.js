// Shared by the API functions: the site's own deals.js, parsed and cached per isolate.
let cache = { etag: null, payload: null };

export async function loadPayload(env, request) {
  const res = await env.ASSETS.fetch(new Request(new URL("/deals.js", request.url)));
  if (!res.ok) throw new Error(`deals.js not served (${res.status})`);
  const etag = res.headers.get("etag") || res.headers.get("last-modified");
  if (cache.payload && etag && cache.etag === etag) return cache.payload;
  const text = await res.text();
  const payload = JSON.parse(text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1));
  cache = { etag, payload };
  return payload;
}

export async function ipHash(request) {
  const ip = request.headers.get("cf-connecting-ip") || "0.0.0.0";
  const day = new Date().toISOString().slice(0, 10); // rotates daily → no long-term identifier
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ip + "|" + day));
  return [...new Uint8Array(buf)].slice(0, 12).map(b => b.toString(16).padStart(2, "0")).join("");
}

/** KV counter; returns true when over `limit` for this key in the current hour bucket. */
export async function overLimit(env, key, limit, ttl = 3700) {
  if (!env.PLAN_KV) return false;
  const bucket = `${key}:${new Date().toISOString().slice(0, 13)}`;
  const n = Number((await env.PLAN_KV.get(bucket)) || 0);
  if (n >= limit) return true;
  await env.PLAN_KV.put(bucket, String(n + 1), { expirationTtl: ttl });
  return false;
}
