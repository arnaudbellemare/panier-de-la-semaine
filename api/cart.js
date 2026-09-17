// Vercel function (Node.js runtime, fetch web handler): cart sync by key (PANIER-XXXX-XXXX) in Vercel KV; optional magic-link email via Resend.
// Same contract as functions/api/cart.js (Cloudflare).
import { json, ipHash, overLimit, KV_ON, kv } from "../lib/vercel.js";

export const config = { maxDuration: 15 };

const ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
const TTL = 180 * 24 * 3600;
const normKey = k => String(k || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
const validKey = k => /^PANIER[A-Z2-9]{8}$/.test(k);
const pretty = k => `PANIER-${k.slice(6, 10)}-${k.slice(10, 14)}`;
const newKey = () => "PANIER" + [...crypto.getRandomValues(new Uint8Array(8))].map(b => ALPHABET[b % ALPHABET.length]).join("");
async function kvKey(k) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("cart:" + k));
  return "cart:" + [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request) {
    const emailOn = Boolean(KV_ON && process.env.RESEND_API_KEY && process.env.MAIL_FROM);
    if (request.method === "GET") return json({ enabled: KV_ON, email: emailOn }, 200, { "cache-control": "public, s-maxage=86400, stale-while-revalidate=604800" });
    if (request.method !== "POST") return json({ error: "method" }, 405);
    if (!KV_ON) return json({ error: "sync_disabled" }, 503);
    if (Number(request.headers.get("content-length") || 0) > 65536) return json({ error: "too_large" }, 413);
    let b;
    try { b = await request.json(); } catch { return json({ error: "bad_json" }, 400); }
    const ip = await ipHash(request);
    if (await overLimit(`cart:${ip}`, 120)) return json({ error: "rate_limited" }, 429);

    if (b.action === "new") return json({ key: pretty(newKey()) });
    const key = normKey(b.key);
    if (!validKey(key)) return json({ error: "bad_key" }, 400);
    const id = await kvKey(key);

    if (b.action === "get") {
      const rec = await kv.get(id);
      return rec ? json(rec) : json({ error: "not_found" }, 404);
    }
    if (b.action === "put") {
      const num = (v, lo, hi) => { const x = Number(v); return Number.isFinite(x) ? Math.min(Math.max(x, lo), hi) : null; };
      const cart = Array.isArray(b.cart) ? b.cart.slice(0, 200).filter(e => Array.isArray(e) && e.length === 2 && Number.isFinite(Number(e[0]))) : [];
      const fav = Array.isArray(b.fav) ? b.fav.slice(0, 500).map(Number).filter(Number.isFinite) : [];
      const rec = { cart, fav, budget: num(b.budget, 0, 100000), people: num(b.people, 0, 50), updated: num(b.updated, 0, 4e12) || Date.now() };
      await kv.set(id, rec, { ex: TTL });
      return new Response(null, { status: 204 });
    }
    if (b.action === "email") {
      if (!emailOn) return json({ error: "email_disabled" }, 503);
      const email = String(b.email || "").trim().slice(0, 200);
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return json({ error: "bad_email" }, 400);
      if (await overLimit(`mail:${ip}`, 3)) return json({ error: "rate_limited" }, 429);
      const site = new URL(request.url).origin, link = `${site}/#k=${pretty(key)}`;
      const r = await fetch("https://api.resend.com/emails", {
        method: "POST", headers: { authorization: `Bearer ${process.env.RESEND_API_KEY}`, "content-type": "application/json" },
        body: JSON.stringify({ from: process.env.MAIL_FROM, to: [email], subject: "Ta liste d'épicerie de la semaine",
          text: `Voici le lien pour retrouver ta liste sur n'importe quel appareil :\n\n${link}\n\nTa clé : ${pretty(key)}\n\nPanier de la semaine, présenté par Gestion Velora`,
          html: `<p>Voici le lien pour retrouver ta liste sur n'importe quel appareil :</p><p><a href="${link}">${link}</a></p><p>Ta clé : <b>${pretty(key)}</b></p><p style="color:#888">Panier de la semaine, présenté par Gestion Velora</p>` }),
      });
      if (!r.ok) { console.error("resend", r.status, await r.text()); return json({ error: "email_failed" }, 502); }
      return new Response(null, { status: 204 });
    }
    return json({ error: "bad_action" }, 400);
  },
};
