// Local stand-in for Vercel: serves web/ statically, routes /api/* to the fetch handlers in api/,
// and (with --mock-redis) runs an in-memory Upstash-REST emulator so the cart/telemetry paths can be
// exercised without a real database. Usage: node scripts/vercel-local.mjs [--port 8794] [--mock-redis]
import http from "node:http";
import { readFile, stat } from "node:fs/promises";
import { join, extname, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const args = process.argv.slice(2);
const PORT = Number(args[args.indexOf("--port") + 1] || 8794);
const ROOT = resolve(new URL("..", import.meta.url).pathname);
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css", ".webp": "image/webp", ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json", ".xml": "application/xml", ".txt": "text/plain; charset=utf-8", ".sh": "text/plain; charset=utf-8", ".webmanifest": "application/manifest+json" };

if (args.includes("--mock-redis")) {
  // Minimal Upstash REST protocol: POST / with ["CMD", ...args] -> {result}; POST /pipeline with [[...],[...]] -> [{result}...]
  const db = new Map();
  const run = ([cmd, ...a]) => {
    cmd = String(cmd).toUpperCase();
    const key = a[0];
    switch (cmd) {
      case "GET": return db.has(key) ? db.get(key) : null;
      case "SET": db.set(key, a[1]); return "OK";
      case "INCR": { const n = Number(db.get(key) || 0) + 1; db.set(key, String(n)); return n; }
      case "EXPIRE": return db.has(key) ? 1 : 0;
      case "LPUSH": { const l = db.get(key) || []; l.unshift(...a.slice(1).reverse()); db.set(key, l); return l.length; }
      case "LTRIM": { const l = db.get(key) || []; db.set(key, l.slice(Number(a[1]), Number(a[2]) + 1)); return "OK"; }
      case "LRANGE": { const l = db.get(key) || []; const e = Number(a[2]); return l.slice(Number(a[1]), e < 0 ? l.length + e + 1 : e + 1); }
      case "HINCRBY": { const h = db.get(key) || {}; h[a[1]] = Number(h[a[1]] || 0) + Number(a[2]); db.set(key, h); return h[a[1]]; }
      case "HGETALL": { const h = db.get(key); return h ? Object.entries(h).flat() : []; }
      default: throw new Error(`mock redis: unsupported ${cmd}`);
    }
  };
  const rport = PORT + 1;
  http.createServer(async (req, res) => {
    let body = ""; for await (const c of req) body += c;
    const j = JSON.parse(body || "[]");
    const out = req.url.startsWith("/pipeline") ? j.map(c => ({ result: run(c) })) : { result: run(j) };
    res.setHeader("content-type", "application/json"); res.end(JSON.stringify(out));
  }).listen(rport, "127.0.0.1", () => console.log(`mock upstash redis on http://127.0.0.1:${rport}`));
  process.env.KV_REST_API_URL = `http://127.0.0.1:${rport}`; process.env.KV_REST_API_TOKEN = "mock";
}

const handlers = {};
for (const name of ["plan", "cart", "telemetry"]) handlers[name] = (await import(pathToFileURL(join(ROOT, "api", `${name}.js`)).href)).default;

http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://127.0.0.1:${PORT}`);
  const m = url.pathname.match(/^\/api\/([a-z]+)$/);
  if (m && handlers[m[1]]) {
    let body = ""; for await (const c of req) body += c;
    const request = new Request(url, { method: req.method, headers: req.headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : body });
    const out = await handlers[m[1]].fetch(request);
    res.writeHead(out.status, Object.fromEntries(out.headers));
    if (out.body) for await (const chunk of out.body) res.write(chunk);
    return res.end();
  }
  let p = join(ROOT, "web", decodeURIComponent(url.pathname));
  try { if ((await stat(p)).isDirectory()) p = join(p, "index.html"); } catch { p += url.pathname.endsWith("/") ? "index.html" : ".html"; }
  try { res.writeHead(200, { "content-type": TYPES[extname(p)] || "application/octet-stream" }); res.end(await readFile(p)); }
  catch { res.writeHead(404); res.end("not found"); }
}).listen(PORT, "127.0.0.1", () => console.log(`site + api on http://127.0.0.1:${PORT}`));
