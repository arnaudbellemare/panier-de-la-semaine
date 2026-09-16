// POST /api/telemetry — anonymous record of what people plan each week (site, artifact, or the
// installed skill). No account, no cookie; the IP is hashed with a daily salt just to rate-limit.
//
// Body: { source: "site"|"artifact"|"skill", kind: "basket"|"ai"|"cart", budget, people, lang,
//         stores: [..], total, items: [{id, qty}] }
// Storage, first that is bound: D1 `DB` (schema.sql) → Analytics Engine `PLANS` → console.log.

import { loadPayload, ipHash, overLimit } from "../_lib/data.js";

const CORS = { "access-control-allow-origin": "*", "access-control-allow-methods": "POST, OPTIONS", "access-control-allow-headers": "content-type" };
const reply = (status, body) => new Response(body ? JSON.stringify(body) : null, { status, headers: { ...CORS, "content-type": "application/json", "cache-control": "no-store" } });

export const onRequestOptions = () => new Response(null, { status: 204, headers: CORS });

export async function onRequestPost({ request, env }) {
  if (Number(request.headers.get("content-length") || 0) > 16384) return reply(413, { error: "too_large" });
  let b;
  try { b = await request.json(); } catch { return reply(400, { error: "bad_json" }); }
  if (!b || typeof b !== "object") return reply(400, { error: "bad_request" });

  const str = (v, n) => typeof v === "string" ? v.slice(0, n) : null;
  const num = (v, lo, hi) => { const x = Number(v); return Number.isFinite(x) ? Math.min(Math.max(x, lo), hi) : null; };
  const rec = {
    ts: new Date().toISOString(),
    source: str(b.source, 20) || "unknown", kind: str(b.kind, 20) || "unknown", lang: str(b.lang, 5),
    budget: num(b.budget, 0, 100000), people: num(b.people, 0, 50), total: num(b.total, 0, 100000),
    stores: Array.isArray(b.stores) ? b.stores.slice(0, 20).map(s => str(s, 20)).filter(Boolean) : [],
    items: Array.isArray(b.items) ? b.items.slice(0, 80).map(i => ({ id: num(i?.id, 0, 1e9), qty: num(i?.qty, 0, 999) })).filter(i => i.id != null) : [],
    ua: str(request.headers.get("user-agent"), 120),
  };

  const ip = await ipHash(request);
  if (await overLimit(env, `tel:${ip}`, 30)) return reply(429, { error: "rate_limited" });

  let week = null, lookup = new Map();
  try { const p = await loadPayload(env, request); week = p.week?.[0] || p.snapshot;
    const c = Object.fromEntries(p.columns.map((k, i) => [k, i]));
    for (const r of p.deals) lookup.set(r[c.id], { desc: r[c.desc], store: r[c.store], cat: r[c.cat] });
  } catch (e) { console.warn("telemetry: deals.js unavailable", e?.message); }

  if (env.DB) {
    const res = await env.DB.prepare(
      "INSERT INTO plans (ts, week, source, kind, budget, people, stores, lang, total, items, ip_hash, ua) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)")
      .bind(rec.ts, week, rec.source, rec.kind, rec.budget, rec.people, rec.stores.join(","), rec.lang, rec.total, JSON.stringify(rec.items), ip, rec.ua).run();
    const planId = res.meta?.last_row_id;
    if (planId && rec.items.length) {
      const stmt = env.DB.prepare("INSERT INTO plan_items (plan_id, deal_id, qty, desc, store, cat) VALUES (?,?,?,?,?,?)");
      await env.DB.batch(rec.items.map(i => { const d = lookup.get(i.id) || {}; return stmt.bind(planId, i.id, i.qty, d.desc || null, d.store || null, d.cat || null); }));
    }
  } else if (env.PLANS) {
    env.PLANS.writeDataPoint({ blobs: [rec.source, rec.kind, rec.stores.join(","), rec.lang || "", week || ""], doubles: [rec.budget || 0, rec.people || 0, rec.total || 0, rec.items.length], indexes: [ip] });
  } else {
    console.log("telemetry", JSON.stringify({ ...rec, week, ip }));
  }
  return reply(204);
}
