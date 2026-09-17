// Vercel function (Node.js runtime, fetch web handler): anonymous record of what people plan each week, stored in Vercel KV.
//   POST {source, kind, budget, people, lang, stores[], total, items[{id, qty}]}  → 204
//   GET ?key=<TELEMETRY_READ_KEY>[&week=YYYY-MM-DD]  → the week's records + top items (owner only)
import { json, loadPayload, ipHash, overLimit, KV_ON, kv } from "../lib/vercel.js";

export const config = { maxDuration: 15 };
const CORS = { "access-control-allow-origin": "*", "access-control-allow-methods": "GET, POST, OPTIONS", "access-control-allow-headers": "content-type" };

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
    if (request.method === "GET") {
      const u = new URL(request.url);
      if (!process.env.TELEMETRY_READ_KEY || u.searchParams.get("key") !== process.env.TELEMETRY_READ_KEY) return json({ error: "forbidden" }, 403, CORS);
      if (!KV_ON) return json({ error: "kv_off" }, 503, CORS);
      const week = u.searchParams.get("week") || (await kv.get("tel:latest_week")) || "";
      const [records, items] = await Promise.all([kv.lrange(`tel:${week}`, 0, 999), kv.hgetall(`telitems:${week}`)]);
      const top = Object.entries(items || {}).sort((a, b) => b[1] - a[1]).slice(0, 50);
      return json({ week, count: records.length, records, top_items: top }, 200, CORS);
    }
    if (request.method !== "POST") return json({ error: "method" }, 405, CORS);
    if (Number(request.headers.get("content-length") || 0) > 16384) return json({ error: "too_large" }, 413, CORS);
    let b;
    try { b = await request.json(); } catch { return json({ error: "bad_json" }, 400, CORS); }
    if (!b || typeof b !== "object") return json({ error: "bad_request" }, 400, CORS);
    const str = (v, n) => typeof v === "string" ? v.slice(0, n) : null;
    const num = (v, lo, hi) => { const x = Number(v); return Number.isFinite(x) ? Math.min(Math.max(x, lo), hi) : null; };
    const rec = {
      ts: new Date().toISOString(), source: str(b.source, 20) || "unknown", kind: str(b.kind, 20) || "unknown", lang: str(b.lang, 5),
      budget: num(b.budget, 0, 100000), people: num(b.people, 0, 50), total: num(b.total, 0, 100000),
      stores: Array.isArray(b.stores) ? b.stores.slice(0, 20).map(s => str(s, 20)).filter(Boolean) : [],
      items: Array.isArray(b.items) ? b.items.slice(0, 80).map(i => ({ id: num(i?.id, 0, 1e9), qty: num(i?.qty, 0, 999) })).filter(i => i.id != null) : [],
    };
    const ip = await ipHash(request);
    if (await overLimit(`tel:${ip}`, 30)) return json({ error: "rate_limited" }, 429, CORS);
    let week = null, lookup = new Map();
    try {
      const p = await loadPayload(request); week = p.week?.[0] || p.snapshot;
      const c = Object.fromEntries(p.columns.map((k, i) => [k, i]));
      for (const r of p.deals) lookup.set(r[c.id], `${r[c.desc]} @ ${r[c.store]}`);
    } catch (e) { console.warn("telemetry: deals.js unavailable", e?.message); }
    rec.week = week; rec.ip = ip;
    if (KV_ON) {
      const wk = week || "unknown";
      await Promise.all([
        kv.lpush(`tel:${wk}`, rec), kv.ltrim(`tel:${wk}`, 0, 9999), kv.expire(`tel:${wk}`, 400 * 24 * 3600), kv.set("tel:latest_week", wk),
        ...rec.items.map(i => kv.hincrby(`telitems:${wk}`, lookup.get(i.id) || String(i.id), 1)), kv.expire(`telitems:${wk}`, 400 * 24 * 3600),
      ]);
    } else {
      console.log("telemetry", JSON.stringify(rec));
    }
    return new Response(null, { status: 204, headers: CORS });
  },
};
