// Shared helpers for the Vercel functions in api/ (mirrors functions/_lib/data.js for Cloudflare).
// Storage: Upstash Redis through the Vercel Marketplace ("Upstash for Redis" injects KV_REST_API_URL/TOKEN;
// a database created in the Upstash console injects UPSTASH_REDIS_REST_URL/TOKEN). Either works.
import { Redis } from "@upstash/redis";

const REDIS_URL = process.env.UPSTASH_REDIS_REST_URL || process.env.KV_REST_API_URL;
const REDIS_TOKEN = process.env.UPSTASH_REDIS_REST_TOKEN || process.env.KV_REST_API_TOKEN;
export const KV_ON = Boolean(REDIS_URL && REDIS_TOKEN);
export const kv = KV_ON ? new Redis({ url: REDIS_URL, token: REDIS_TOKEN }) : null;

export const json = (obj, status = 200, extra = {}) =>
  new Response(obj == null ? null : JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra } });

let cache = { etag: null, payload: null, at: 0 };
const PAYLOAD_TTL = 10 * 60 * 1000; // deals change once a day; re-check the CDN copy at most every 10 min per instance
export async function loadPayload(request) {
  if (cache.payload && Date.now() - cache.at < PAYLOAD_TTL) return cache.payload;
  const res = await fetch(new URL("/deals.js", request.url), { headers: { "user-agent": "panier-api", ...(cache.etag ? { "if-none-match": cache.etag } : {}) } });
  if (res.status === 304 && cache.payload) { cache.at = Date.now(); return cache.payload; }
  if (!res.ok) throw new Error(`deals.js not served (${res.status})`);
  const text = await res.text();
  const payload = JSON.parse(text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1));
  cache = { etag: res.headers.get("etag"), payload, at: Date.now() };
  return payload;
}

export function clientIp(request) {
  return (request.headers.get("x-forwarded-for") || request.headers.get("x-real-ip") || "0.0.0.0").split(",")[0].trim();
}

export async function ipHash(request) {
  const day = new Date().toISOString().slice(0, 10); // daily salt: no long-lived identifier
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(clientIp(request) + "|" + day));
  return [...new Uint8Array(buf)].slice(0, 12).map(b => b.toString(16).padStart(2, "0")).join("");
}

/** Hourly counter in KV; true when over `limit`. Without KV the limit is skipped. */
export async function overLimit(key, limit, ttl = 3700) {
  if (!KV_ON) return false;
  const bucket = `${key}:${new Date().toISOString().slice(0, 13)}`;
  const n = await kv.incr(bucket);
  if (n === 1) await kv.expire(bucket, ttl);
  return n > limit;
}

export function sameOrigin(request) {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  const self = new URL(request.url).origin;
  return origin === self || (process.env.ALLOWED_ORIGIN && origin === process.env.ALLOWED_ORIGIN);
}
