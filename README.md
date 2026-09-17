# Panier de la semaine

Public website of every grocery & pharmacy flyer deal in Québec (IGA, Metro, Maxi, Provigo, Super C,
Brunet, Jean Coutu, Familiprix, Uniprix), refreshed automatically every day, with an AI meal planner
that builds a week's menu + shopping list for a budget. Presented by [Gestion Velora](https://www.gestionvelora.com/).

```
GitHub Actions (cron)  ──scrape──▶  data/deals/*.parquet  ──web.py──▶  web/{index.html, deals.js, atlas-*.webp, hq/}
        │                                                                         │ git push
        └──────────────────────────────────────────────────────────────▶  Vercel (static web/ + api/*.js)
                                                                                  │
                                                                     api/plan.js → Claude (streaming)
```

## Legal, read before launch

The data comes from [supermarches.ca](https://supermarches.ca/epicerie.asp), whose terms say
*usage personnel et non commercial uniquement* and forbid reproduction/distribution. A public sponsored
site republishing their compilation and product images needs their **written permission**
(K2Net Technologies). Until then, `product_images = false` in `site.toml` drops the thumbnails (the
most exposed part); prices themselves are facts. The footer links to every retailer's official flyer.

## What the page does

- **Spéciaux**, every deal, grouped by aisle, with product photos, store tag, price and $/100 g;
  ♥ to like, **+ Panier** to add (quantities in lb / units), a cart drawer with per-store subtotals and
  "il te reste X $" against the budget, copy-as-text.
- **Cart that follows you**, *Retrouver ce panier à l'épicerie* in the cart drawer creates a key
  (`PANIER-XXXX-XXXX`) stored in Redis (Upstash) for 180 days; the device remembers it and syncs every
  change. On the phone: scan the QR, open the link (`/#k=…`), type the key, or, with
  `RESEND_API_KEY` + `MAIL_FROM` set, get the link by email. No account, no password; the key is the
  credential. Cart lines keep a snapshot of the product so they survive Thursday's flyer change
  (shown as *circulaire passée*).
- **Planifier la semaine** (no AI, instant), fills the budget with the best-value deals across
  protein / produce / dairy / pantry / bakery / frozen, one item per family, realistic package sizes,
  then proposes 7 dinners from a dish table and a per-store list; *Tout ajouter au panier*.
- **Menu détaillé par Claude** (optional), streams a full menu + list from `/api/plan`; shown only
  when the API is configured (or inside the claude.ai artifact viewer).
- **Sponsor**, "Présenté par Gestion Velora" lives in the sticky store bar (always visible while
  scrolling and when you click a store), in a strip mid-page, in the cart drawer, the footer and JSON-LD.
- **Photos**, the source only serves 65 × 65 px images; `web.py` super-resolves them 4× with
  Real-ESRGAN general-v3 (spandrel + torch CPU, ~0.03 s/image, cached in `data/images_hq/`), packs
  160 px tiles into content-hashed sheets `web/atlas-<n>.<hash>.webp` (240 tiles each, most-shown first) for the product grid, and writes one 256 px file per image in
  `web/hq/` for the large tiles (only the few on screen are fetched). `super_resolution = false` →
  plain Lanczos; `product_images = false` → no photos.
- **Install in your own assistant**, `curl -fsSL <site>/install.sh | sh` installs the `panier` skill
  for Claude Code and Codex (`~/.claude/skills/panier`, `~/.codex/skills/panier`); it reads the site's
  `deals.js`, plans the week (menu, per-store list, and recipes with prep and cooking steps), and
  reports the chosen items.

## Languages

The French page is the source of truth (`templates/index.html`, `templates/page.html`, the texts in `geo.py`).
`web.py` renders it twice: `/` (fr-CA) and `/en/` (en-CA, plus `/en/about/`, `/en/services/`, `/en/pricing/`,
`/en/news/`, `/en/contact/`). The English build applies the dictionary in `i18n.py` (exact French string → English,
with quotes/tags where a bare word would collide with the data: aisle names, regexes and product fields stay French
because they match the scraped data; the page shows aisle names through `catLabel()`). The build fails if French
survives in the English output (`check_english`), so a new string cannot ship untranslated: add it to `i18n.EN`.
Each page links its twin (`hreflang`, the FR/EN switch in the header), the sitemap lists both, `og-en.png` is the
English share image, and the AI menu follows the page language.

### English product names

`translate.py` runs after each scrape and translates the new product descriptions and note segments into
`data/translations/fr-en.json` (committed; only new strings are translated). With the repository secret
`ANTHROPIC_API_KEY` (*Settings → Secrets and variables → Actions*) it uses Claude Haiku, which knows Québec
grocery vocabulary, for about 0,20 $ a week; strings translated before the key existed are upgraded on the
next runs (`mt.json` lists them). Without the key it runs the offline Helsinki-NLP opus-mt-fr-en model on the
runner (free, decent, with a glossary for its known slips). `web.py` ships the names in `web/deals-en.js`,
loaded by the English page only; matching, search and the planner keep working on the French text.

## SEO / GEO (AI search)

Audited with the local GEO Optimizer engine (`~/GEOoptimization`, same checks as `geosition run`):
supermarches.ca scores **20/100** (critical); this site scores **89/100** (excellent) on the local
build, ~92 once the domain is live. `geo.py` regenerates everything on each build so numbers stay fresh:

- `robots.txt` with explicit allows for AI citation bots (OAI-SearchBot, PerplexityBot, ClaudeBot, Google-Extended…)
- `llms.txt` (+ `llms-full.txt` with this week's best deals per aisle and the FAQ)
- `/ai/summary.json`, `/ai/faq.json`, `/ai/service.json`, `/.well-known/ai.txt`
- `feed.xml`, Atom, one entry per flyer week; `og.png`, 1200×630 with the week's numbers
- JSON-LD graph: Organization (Gestion Velora's real entity data from `site.toml → [sponsor.entity]`),
  WebSite, WebApplication, Dataset, FAQPage, BreadcrumbList
- On-page: H1, "Comment ça marche", visible FAQ (question headings with ids), À propos; sub-pages
  `/a-propos/`, `/contact/`, `/services/`, `/prix/`, `/actualites/` (weekly recap from the parquet history)
- `_redirects` for `/about`, `/pricing`, `/blog`; CSS / JS / icon sprite as separate cached files

Re-audit locally: run `node scripts/vercel-local.mjs` then `geosition run` against the deployed domain (the CLI refuses
private addresses; for localhost, call `geo_optimizer.core.audit.run_full_audit` with the SSRF validator relaxed).

## Telemetry

`POST /api/telemetry` records what people plan (source site/artifact/skill, kind basket/ai/cart,
budget, people, stores, chosen deal ids + quantities, week). No cookies or accounts; IPs are hashed
with a daily salt only for rate limiting; Do-Not-Track is honoured client-side. Storage on Vercel:
Redis lists per week (`tel:<week>`, 10 000 most recent) plus a per-week counter of chosen items
(`telitems:<week>`); read them with the owner key:

```bash
curl "https://www.rabaisepicerie.com/api/telemetry?key=$TELEMETRY_READ_KEY"            # latest week: records + top items
curl "https://www.rabaisepicerie.com/api/telemetry?key=$TELEMETRY_READ_KEY&week=2026-09-17"
```

(The Cloudflare variant in `functions/` writes to D1, `schema.sql`.)

## Layout

| Path | What |
|---|---|
| `scrape.py` | fetches every category page → `data/deals/snapshot_date=YYYY-MM-DD/deals.parquet` (+ `reports/latest.{md,csv}`) |
| `web.py` | builds the site: `web/deals.js`, `web/atlas-*.webp` (Real-ESRGAN-upscaled thumbnail sheets), renders `templates/index.html` → `web/index.html` (+ `web/artifact.html` for the claude.ai preview), `web/sitemap.xml`, copies `skills/panier` → `web/skill/` |
| `templates/index.html` | the page template (`{{placeholders}}` from `site.toml`) |
| `assets/stores/*.webp` | retailer logos (from the retailers' sites / Wikimedia Commons), embedded into `deals.js` as data URIs |
| `web/planner.js` | prompt builder shared by the page and the API |
| `geo.py`, `templates/page.html` | GEO files (robots, llms, ai json, feed, og.png, JSON-LD, FAQ) and the sub-pages, both languages |
| `i18n.py` | French → English dictionary for the page, aisle labels, and the leftover check |
| `translate.py` | product names FR → EN (Claude or offline opus-mt), cache in `data/translations/` |
| `web/install.sh` | one-line installer for the `panier` skill |
| `skills/panier/` | the installable skill (`SKILL.md` + dependency-free `panier.py`) |
| `api/plan.js` | Vercel function: `GET` capability probe (CDN-cached), `POST` streams a menu from Claude |
| `api/telemetry.js` | Vercel function: anonymous plan records → Redis; `GET ?key=` for the owner |
| `api/cart.js` | Vercel function: cart sync by key (Redis, 180 d), optional magic-link email via Resend |
| `lib/vercel.js` | shared: Redis client, cached `deals.js` loader, IP hashing, hourly rate counter |
| `vercel.json`, `.vercelignore` | static output = `web/`, redirects, cache headers; what not to upload |
| `scripts/vercel-local.mjs` | local stand-in: serves `web/` + `api/` with an in-memory Redis emulator |
| `functions/`, `wrangler.toml`, `schema.sql` | the same three endpoints for Cloudflare Pages (KV + D1), kept as an alternative |
| `.github/workflows/refresh.yml` | cron: daily 07:30 Montréal + Thursdays 06:00/09:00/12:00; commits `data/deals` + `web/` as the repo owner (Vercel only deploys the owner's commits on Hobby) |
| `site.toml` | site name/URL, sponsor, source, `plan_api`, `telemetry_api`, `product_images`, `super_resolution` |
| `household.toml` | default budget/people/staples; `artifact_url` (private preview) |
| `query.py`, `menu.py` | local CLI over the parquet history; chat digest for the `/epicerie` skill |

## Deploy (one-time, ~20 min)

1. **GitHub**, push this repo (public or private, both work with Actions):
   ```bash
   gh repo create panier-de-la-semaine --private --source . --push
   ```
   In *Settings → Actions → General*, allow workflows **read and write** permissions (the cron commits).
   Run *Refresh deals* once from the Actions tab to confirm it commits.

2. **Vercel**, *Add New → Project → Import* the repo. `vercel.json` already sets Framework = Other,
   no build, Output Directory = `web`, so the import needs no settings. Then in *Project → Settings*:
   - *Environment Variables*: `ANTHROPIC_API_KEY` (console.anthropic.com) turns on "Menu détaillé par
     Claude". Optional: `PLAN_MODEL` (default `claude-opus-5`), `PLAN_EFFORT` (`medium`),
     `PLAN_PER_IP_HOURLY` (`5`), `PLAN_DAILY_CAP` (`100`), `TELEMETRY_READ_KEY` (any long random
     string; lets you read the telemetry), `ALLOWED_ORIGIN` (an extra origin allowed to call `/api/plan`).
   - *Storage → Create database → Upstash for Redis* (Marketplace, free tier) and connect it to the
     project: it injects `KV_REST_API_URL` / `KV_REST_API_TOKEN`, which enables rate limits, **cart
     sync** and telemetry. Without it the page hides the sync panel and telemetry just logs.
   - Optional: `RESEND_API_KEY` + `MAIL_FROM` (a sender on a domain verified at resend.com) to enable
     "m'envoyer le lien de mon panier".
   - Redeploy once after adding variables (functions read them at start).
   - **Commit authors**: on a Hobby account Vercel refuses to deploy a commit from a private repo unless
     its author is the account owner. The cron therefore commits as
     `<id>+<login>@users.noreply.github.com`; commit locally with a verified GitHub email too
     (`git config user.email`), or you get "Deployment was blocked".

3. **Domain**: `rabaisepicerie.com` is registered at Squarespace and attached to the Vercel project
   (apex `A 216.198.79.1` → 308 to `www`, `www CNAME <project>.vercel-dns-017.com`). To move or add a
   host: Vercel *Project → Settings → Domains → Add*, then create the record Vercel shows in
   Squarespace *Domains → DNS → DNS Settings → Custom Records* (Squarespace refuses a CNAME on `@`,
   so the apex needs the A record). The certificate is automatic.

4. **`site.toml`**, `url` must be the canonical host, `https://www.rabaisepicerie.com` (it feeds canonical, sitemap, robots, llms, og:image, the skill and installer); rebuild and push.

5. **Search Console**, add the property, submit `https://www.rabaisepicerie.com/sitemap.xml`.

### Staying inside the Vercel Hobby limits

Per visit the page loads `deals.js` (~0.5 MB), one atlas sheet (~0.7 MB, the 240 products the default
view shows; other sheets only when an aisle is expanded or filtered), a handful of 256 px photos for
the picks, and the hero. Sheets are content-hashed and cached for a year; `deals.js` for 15 min.
The two capability probes (`GET /api/plan`, `GET /api/cart`) are cached at the CDN for a day, so a
page view invokes no function; only planning, cart sync and telemetry do. The workflow commits only
when the data changed, so there is at most one deployment per run.

### Cost of the planner

One plan ≈ 8k input + 1.5k output tokens. On `claude-opus-5` that is about **0,08 $ per plan**;
`claude-sonnet-5` ≈ 0,03 $; `claude-haiku-4-5` ≈ 0,015 $. With the default caps (5/IP/hour, 100/day)
the worst case is ≈ 8 $/day on Opus. Lower `PLAN_DAILY_CAP` or switch `PLAN_MODEL` in the Vercel vars.

### Local dev

```bash
uv run --script scrape.py            # fresh snapshot
uv run --script web.py --no-refresh  # rebuild web/
npm install && node scripts/vercel-local.mjs --mock-redis     # http://127.0.0.1:8794, site + /api/* with an in-memory Redis
```
Export `ANTHROPIC_API_KEY=…` before starting the local server to exercise the planner. The Cloudflare
variant runs with `npx wrangler pages dev web --compatibility-flags nodejs_compat` and `.dev.vars`.

## Sponsor links

`site.toml → [sponsor]` drives the "Présenté par" strip, the footer, and the JSON-LD `sponsor`/`publisher`
- three do-follow links to gestionvelora.com. If the arrangement is a paid placement rather than
self-ownership, Google's guidelines ask for `rel="sponsored"` on those anchors (templates/index.html).
The V monogram is `web/sponsor-mark.webp` (from gestionvelora.com).

## Private preview (artifact) and the `/epicerie` skill

The claude.ai artifact (URL in `household.toml`) is a private copy of the same page whose planner runs
on the viewer's own Claude account; the `epicerie` Claude Code skill can plan in chat, edit
`household.toml`, and republish it. Once the public site is live the artifact is optional.
