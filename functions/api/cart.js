// /api/cart — password-less cart sync so a basket built at home shows up on the phone in the store.
//
//   GET  /api/cart                      → {enabled, email}          (feature flags for the page)
//   POST /api/cart {action:"new"}       → {key}                     a fresh cart key (PANIER-XXXX-XXXX)
//   POST /api/cart {action:"get", key}  → {cart, fav, budget, people, updated} | 404
//   POST /api/cart {action:"put", key, cart, fav, budget, people, updated} → 204   (last write wins)
//   POST /api/cart {action:"email", key, email} → 204   sends a magic link with the key (Resend), if configured
//
// Storage: KV `PLAN_KV` under cart:<sha256(key)> with a 180-day TTL refreshed on every write. The key itself
// is the only credential (≈59 bits, unguessable); it is never stored in clear. Vars: RESEND_API_KEY, MAIL_FROM.

import { ipHash, overLimit } from "../_lib/data.js";

const ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"; // no 0/O/1/I
const TTL = 180 * 24 * 3600;
const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });

const normKey = k => String(k || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
const validKey = k => /^PANIER[A-Z2-9]{8}$/.test(k);
const pretty = k => `PANIER-${k.slice(6, 10)}-${k.slice(10, 14)}`;

function newKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return "PANIER" + [...bytes].map(b => ALPHABET[b % ALPHABET.length]).join("");
}
async function kvKey(k) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("cart:" + k));
  return "cart:" + [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

export async function onRequestGet({ env }) {
  return json({ enabled: Boolean(env.PLAN_KV), email: Boolean(env.PLAN_KV && env.RESEND_API_KEY && env.MAIL_FROM) });
}

export async function onRequestPost({ request, env }) {
  if (!env.PLAN_KV) return json({ error: "sync_disabled" }, 503);
  if (Number(request.headers.get("content-length") || 0) > 65536) return json({ error: "too_large" }, 413);
  let b;
  try { b = await request.json(); } catch { return json({ error: "bad_json" }, 400); }
  const ip = await ipHash(request);
  if (await overLimit(env, `cart:${ip}`, 120)) return json({ error: "rate_limited" }, 429);

  if (b.action === "new") return json({ key: pretty(newKey()) });

  const key = normKey(b.key);
  if (!validKey(key)) return json({ error: "bad_key" }, 400);
  const id = await kvKey(key);

  if (b.action === "get") {
    const rec = await env.PLAN_KV.get(id, "json");
    return rec ? json(rec) : json({ error: "not_found" }, 404);
  }
  if (b.action === "put") {
    const num = (v, lo, hi) => { const x = Number(v); return Number.isFinite(x) ? Math.min(Math.max(x, lo), hi) : null; };
    const cart = Array.isArray(b.cart) ? b.cart.slice(0, 200).filter(e => Array.isArray(e) && e.length === 2 && Number.isFinite(Number(e[0]))) : [];
    const fav = Array.isArray(b.fav) ? b.fav.slice(0, 500).map(Number).filter(Number.isFinite) : [];
    const rec = { cart, fav, budget: num(b.budget, 0, 100000), people: num(b.people, 0, 50), updated: num(b.updated, 0, 4e12) || Date.now() };
    await env.PLAN_KV.put(id, JSON.stringify(rec), { expirationTtl: TTL });
    return new Response(null, { status: 204 });
  }
  if (b.action === "email") {
    if (!(env.RESEND_API_KEY && env.MAIL_FROM)) return json({ error: "email_disabled" }, 503);
    const email = String(b.email || "").trim().slice(0, 200);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return json({ error: "bad_email" }, 400);
    if (await overLimit(env, `mail:${ip}`, 3)) return json({ error: "rate_limited" }, 429);
    const site = new URL(request.url).origin, link = `${site}/#k=${pretty(key)}`;
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST", headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
      body: JSON.stringify({ from: env.MAIL_FROM, to: [email], subject: "Ton panier de la semaine",
        text: `Voici le lien pour retrouver ton panier sur n'importe quel appareil :\n\n${link}\n\nTa clé : ${pretty(key)}\n\nPanier de la semaine — présenté par Gestion Velora`,
        html: `<p>Voici le lien pour retrouver ton panier sur n'importe quel appareil :</p><p><a href="${link}">${link}</a></p><p>Ta clé : <b>${pretty(key)}</b></p><p style="color:#888">Panier de la semaine — présenté par Gestion Velora</p>` }),
    });
    if (!r.ok) { console.error("resend", r.status, await r.text()); return json({ error: "email_failed" }, 502); }
    return new Response(null, { status: 204 });
  }
  return json({ error: "bad_action" }, 400);
}
