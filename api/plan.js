// Vercel function (Node.js runtime, fetch web handler): POST /api/plan streams a weekly menu from Claude; GET reports {enabled, model}.
// Same contract as functions/api/plan.js (Cloudflare). The prompt is built server-side from the site's deals.js.
import Anthropic from "@anthropic-ai/sdk";
import { buildPrompt } from "../web/planner.js";
import { json, loadPayload, ipHash, overLimit, sameOrigin } from "../lib/vercel.js";

export const config = { maxDuration: 120 };

export default {
  async fetch(request) {
    if (request.method === "GET")  // capability probe, served from the CDN cache so page loads don't invoke the function
      return json({ enabled: Boolean(process.env.ANTHROPIC_API_KEY), model: process.env.PLAN_MODEL || "claude-opus-5" }, 200, { "cache-control": "public, s-maxage=86400, stale-while-revalidate=604800" });
    if (request.method !== "POST") return json({ error: "method" }, 405);
    if (!process.env.ANTHROPIC_API_KEY) return json({ error: "planner_disabled" }, 503);
    if (!sameOrigin(request)) return json({ error: "forbidden" }, 403);

    let body;
    try { body = await request.json(); } catch { return json({ error: "bad_json" }, 400); }
    if (!body || typeof body !== "object") return json({ error: "bad_request" }, 400);
    if (!Array.isArray(body.stores) || body.stores.length > 20) return json({ error: "bad_stores" }, 400);

    const ip = await ipHash(request);
    if (await overLimit(`day:plan`, Number(process.env.PLAN_DAILY_CAP || 100), 90000)) return json({ error: "daily_cap" }, 503);
    if (await overLimit(`ip:plan:${ip}`, Number(process.env.PLAN_PER_IP_HOURLY || 5))) return json({ error: "rate_limited", retry_after: 3600 }, 429);

    let prompt;
    try { prompt = buildPrompt(await loadPayload(request), body); }
    catch (e) { console.error(e); return json({ error: "data_unavailable" }, 503); }

    const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY, maxRetries: 1 });
    const stream = client.messages.stream({
      model: process.env.PLAN_MODEL || "claude-opus-5",
      max_tokens: 7000,
      system: prompt.system,
      messages: [{ role: "user", content: prompt.user }],
      output_config: { effort: process.env.PLAN_EFFORT || "medium" },
    });

    const { readable, writable } = new TransformStream();
    const writer = writable.getWriter();
    const enc = new TextEncoder();
    (async () => {
      try {
        for await (const event of stream) {
          if (event.type === "content_block_delta" && event.delta.type === "text_delta") await writer.write(enc.encode(event.delta.text));
        }
        const final = await stream.finalMessage();
        if (final.stop_reason === "max_tokens") await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(réponse coupée : réduis le nombre de magasins ou de repas)_" : "\n\n_(cut short: pick fewer stores or meals)_"));
        if (final.stop_reason === "refusal") await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(Claude a décliné cette demande : change les notes et réessaie)_" : "\n\n_(Claude declined this request: change the notes and try again)_"));
      } catch (e) {
        console.error("stream error", e?.status, e?.message);
        await writer.write(enc.encode(prompt.lang === "fr" ? "\n\n_(interruption : réessaie dans un instant)_" : "\n\n_(interrupted: try again in a moment)_")).catch(() => {});
      } finally {
        await writer.close().catch(() => {});
      }
    })();

    return new Response(readable, { headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store", "x-plan-deals": String(prompt.n), "x-plan-stores": prompt.stores.join(",") } });
  },
};
