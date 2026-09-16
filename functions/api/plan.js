// Cloudflare Pages Function: POST /api/plan  → streams a weekly menu from Claude.
// GET /api/plan → {enabled, model} so the page can show or hide the planner.
//
// The prompt is built SERVER-SIDE from the site's own deals.js, so the endpoint
// can't be used as a general-purpose Claude proxy. Abuse controls: same-origin
// only, per-IP hourly limit and a global daily cap (both via a KV namespace bound
// as PLAN_KV; without KV the limits are skipped and a warning is logged).
//
// Bindings / vars (wrangler.toml or the Pages dashboard):
//   ANTHROPIC_API_KEY   secret, required
//   PLAN_KV             KV namespace, recommended
//   PLAN_MODEL          default "claude-opus-5"
//   PLAN_EFFORT         low | medium | high (default medium — plans are arithmetic, not research)
//   PLAN_PER_IP_HOURLY  default 5
//   PLAN_DAILY_CAP      default 300
//   ALLOWED_ORIGIN      optional extra origin allowed to call the API

import Anthropic from "@anthropic-ai/sdk";
import { buildPrompt } from "../../web/planner.js";

const JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" };
const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: JSON_HEADERS });

let cache = { etag: null, payload: null };

async function loadPayload(env, request) {
  const res = await env.ASSETS.fetch(new Request(new URL("/deals.js", request.url)));
  if (!res.ok) throw new Error(`deals.js not served (${res.status})`);
  const etag = res.headers.get("etag") || res.headers.get("last-modified");
  if (cache.payload && etag && cache.etag === etag) return cache.payload;
  const text = await res.text();
  const payload = JSON.parse(text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1));
  cache = { etag, payload };
  return payload;
}

function sameOrigin(request, env) {
  const origin = request.headers.get("origin");
  if (!origin) return true; // same-origin fetches from older browsers omit it; CSRF is moot for a JSON POST
  const self = new URL(request.url).origin;
  return origin === self || (env.ALLOWED_ORIGIN && origin === env.ALLOWED_ORIGIN);
}

async function sha(s) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(buf)].slice(0, 12).map(b => b.toString(16).padStart(2, "0")).join("");
}

async function checkLimits(env, request) {
  if (!env.PLAN_KV) { console.warn("PLAN_KV not bound — rate limits disabled"); return null; }
  const ip = request.headers.get("cf-connecting-ip") || "0.0.0.0";
  const now = new Date();
  const hour = now.toISOString().slice(0, 13), day = now.toISOString().slice(0, 10);
  const ipKey = `ip:${await sha(ip)}:${hour}`, dayKey = `day:${day}`;
  const [ipN, dayN] = await Promise.all([env.PLAN_KV.get(ipKey), env.PLAN_KV.get(dayKey)]);
  const perIp = Number(env.PLAN_PER_IP_HOURLY || 5), cap = Number(env.PLAN_DAILY_CAP || 300);
  if (Number(dayN || 0) >= cap) return json({ error: "daily_cap" }, 503);
  if (Number(ipN || 0) >= perIp) return json({ error: "rate_limited", retry_after: 3600 }, 429);
  await Promise.all([
    env.PLAN_KV.put(ipKey, String(Number(ipN || 0) + 1), { expirationTtl: 3700 }),
    env.PLAN_KV.put(dayKey, String(Number(dayN || 0) + 1), { expirationTtl: 90000 }),
  ]);
  return null;
}

export async function onRequestGet({ env }) {
  return json({ enabled: Boolean(env.ANTHROPIC_API_KEY), model: env.PLAN_MODEL || "claude-opus-5" });
}

export async function onRequestPost(context) {
  const { request, env } = context;
  if (!env.ANTHROPIC_API_KEY) return json({ error: "planner_disabled" }, 503);
  if (!sameOrigin(request, env)) return json({ error: "forbidden" }, 403);

  let body;
  try { body = await request.json(); } catch { return json({ error: "bad_json" }, 400); }
  if (!body || typeof body !== "object") return json({ error: "bad_request" }, 400);
  if (!Array.isArray(body.stores) || body.stores.length > 20) return json({ error: "bad_stores" }, 400);

  const limited = await checkLimits(env, request);
  if (limited) return limited;

  let prompt;
  try { prompt = buildPrompt(await loadPayload(env, request), body); }
  catch (e) { console.error(e); return json({ error: "data_unavailable" }, 503); }

  const client = new Anthropic({ apiKey: env.ANTHROPIC_API_KEY, maxRetries: 1 });
  const stream = client.messages.stream({
    model: env.PLAN_MODEL || "claude-opus-5",
    max_tokens: 4000,
    system: prompt.system,
    messages: [{ role: "user", content: prompt.user }],
    output_config: { effort: env.PLAN_EFFORT || "medium" },
  });

  const { readable, writable } = new TransformStream();
  const writer = writable.getWriter();
  const enc = new TextEncoder();
  const pump = (async () => {
    try {
      for await (const event of stream) {
        if (event.type === "content_block_delta" && event.delta.type === "text_delta") {
          await writer.write(enc.encode(event.delta.text));
        }
      }
      const final = await stream.finalMessage();
      if (final.stop_reason === "max_tokens") await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(réponse coupée — réduis le nombre de magasins ou de repas)_" : "\n\n_(cut short — pick fewer stores or meals)_"));
      if (final.stop_reason === "refusal") await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(Claude a décliné cette demande — change les notes et réessaie)_" : "\n\n_(Claude declined this request — change the notes and try again)_"));
    } catch (e) {
      console.error("stream error", e?.status, e?.message);
      await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(interruption — réessaie dans un instant)_" : "\n\n_(interrupted — try again in a moment)_")).catch(() => {});
    } finally {
      await writer.close().catch(() => {});
    }
  })();
  context.waitUntil(pump);

  return new Response(readable, {
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "no-store",
      "x-plan-deals": String(prompt.n),
      "x-plan-stores": prompt.stores.join(","),
    },
  });
}
