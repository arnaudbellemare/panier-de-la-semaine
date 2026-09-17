# Panier de la semaine

Public website of every grocery & pharmacy flyer deal in Québec (IGA, Metro, Maxi, Provigo, Super C,
Brunet, Jean Coutu, Familiprix, Uniprix), refreshed automatically every day, with an AI meal planner
that builds a week's menu + shopping list for a budget. Presented by [Gestion Velora](https://www.gestionvelora.com/).

```
GitHub Actions (cron)  ──scrape──▶  data/deals/*.parquet  ──web.py──▶  web/{index.html, deals.js, atlas.webp}
        │                                                                         │ git push
        └──────────────────────────────────────────────────────────────▶  Cloudflare Pages (static + /api/plan)
                                                                                  │
                                                                     functions/api/plan.js → Claude (streaming)
```

## Legal — read before launch

The data comes from [supermarches.ca](https://supermarches.ca/epicerie.asp), whose terms say
*usage personnel et non commercial uniquement* and forbid reproduction/distribution. A public sponsored
site republishing their compilation and product images needs their **written permission**
(K2Net Technologies). Until then, `product_images = false` in `site.toml` drops the thumbnails (the
most exposed part); prices themselves are facts. The footer links to every retailer's official flyer.

## What the page does

- **Spéciaux** — every deal, grouped by aisle, with product photos, store tag, price and $/100 g;
  ♥ to like, **+ Panier** to add (quantities in lb / units), a cart drawer with per-store subtotals and
  "il te reste X $" against the budget, copy-as-text.
- **Cart that follows you** — *Retrouver ce panier à l'épicerie* in the cart drawer creates a key
  (`PANIER-XXXX-XXXX`) stored in Cloudflare KV for 180 days; the device remembers it and syncs every
  change. On the phone: scan the QR, open the link (`/#k=…`), type the key, or — with
  `RESEND_API_KEY` + `MAIL_FROM` set — get the link by email. No account, no password; the key is the
  credential. Cart lines keep a snapshot of the product so they survive Thursday's flyer change
  (shown as *circulaire passée*).
- **Planifier la semaine** (no AI, instant) — fills the budget with the best-value deals across
  protein / produce / dairy / pantry / bakery / frozen, one item per family, realistic package sizes,
  then proposes 7 dinners from a dish table and a per-store list; *Tout ajouter au panier*.
- **Menu détaillé par Claude** (optional) — streams a full menu + list from `/api/plan`; shown only
  when the API is configured (or inside the claude.ai artifact viewer).
- **Sponsor** — "Présenté par Gestion Velora" lives in the sticky store bar (always visible while
  scrolling and when you click a store), in a strip mid-page, in the cart drawer, the footer and JSON-LD.
- **Photos** — the source only serves 65 × 65 px images; `web.py` super-resolves them 4× with
  Real-ESRGAN general-v3 (spandrel + torch CPU, ~0.03 s/image, cached in `data/images_hq/`), packs
  160 px tiles into `web/atlas.webp` for the product grid, and writes one 256 px file per image in
  `web/hq/` for the large tiles (only the few on screen are fetched). `super_resolution = false` →
  plain Lanczos; `product_images = false` → no photos.
- **Install in your own assistant** — `curl -fsSL <site>/install.sh | sh` installs the `panier` skill
  for Claude Code and Codex (`~/.claude/skills/panier`, `~/.codex/skills/panier`); it reads the site's
  `deals.js`, plans the week (menu, per-store list, and recipes with prep and cooking steps), and
  reports the chosen items.

## SEO / GEO (AI search)

Audited with the local GEO Optimizer engine (`~/GEOoptimization`, same checks as `geosition run`):
supermarches.ca scores **20/100** (critical); this site scores **89/100** (excellent) on the local
build, ~92 once the domain is live. `geo.py` regenerates everything on each build so numbers stay fresh:

- `robots.txt` with explicit allows for AI citation bots (OAI-SearchBot, PerplexityBot, ClaudeBot, Google-Extended…)
- `llms.txt` (+ `llms-full.txt` with this week's best deals per aisle and the FAQ)
- `/ai/summary.json`, `/ai/faq.json`, `/ai/service.json`, `/.well-known/ai.txt`
- `feed.xml` — Atom, one entry per flyer week; `og.png` — 1200×630 with the week's numbers
- JSON-LD graph: Organization (Gestion Velora's real entity data from `site.toml → [sponsor.entity]`),
  WebSite, WebApplication, Dataset, FAQPage, BreadcrumbList
- On-page: H1, "Comment ça marche", visible FAQ (question headings with ids), À propos; sub-pages
  `/a-propos/`, `/contact/`, `/services/`, `/prix/`, `/actualites/` (weekly recap from the parquet history)
- `_redirects` for `/about`, `/pricing`, `/blog`; CSS / JS / icon sprite as separate cached files

Re-audit locally: run `wrangler pages dev` then `geosition run` against the deployed domain (the CLI refuses
private addresses; for localhost, call `geo_optimizer.core.audit.run_full_audit` with the SSRF validator relaxed).

## Telemetry

`POST /api/telemetry` records what people plan (source site/artifact/skill, kind basket/ai/cart,
budget, people, stores, chosen deal ids + quantities, week). No cookies or accounts; IPs are hashed
with a daily salt only for rate limiting; Do-Not-Track is honoured client-side. Storage: Cloudflare D1
(`schema.sql`, tables `plans` and `plan_items`) when bound as `DB`; otherwise Analytics Engine
(`PLANS`) or console. Useful queries:

```bash
npx wrangler d1 execute panier --remote --command "SELECT week, kind, count(*) n, round(avg(budget)) budget FROM plans GROUP BY 1,2 ORDER BY 1 DESC"
npx wrangler d1 execute panier --remote --command "SELECT desc, store, count(*) n FROM plan_items GROUP BY 1,2 ORDER BY n DESC LIMIT 25"
```

## Layout

| Path | What |
|---|---|
| `scrape.py` | fetches every category page → `data/deals/snapshot_date=YYYY-MM-DD/deals.parquet` (+ `reports/latest.{md,csv}`) |
| `web.py` | builds the site: `web/deals.js`, `web/atlas.webp` (Real-ESRGAN-upscaled thumbnail sprite), renders `templates/index.html` → `web/index.html` (+ `web/artifact.html` for the claude.ai preview), `web/sitemap.xml`, copies `skills/panier` → `web/skill/` |
| `templates/index.html` | the page template (`{{placeholders}}` from `site.toml`) |
| `assets/stores/*.webp` | retailer logos (from the retailers' sites / Wikimedia Commons), embedded into `deals.js` as data URIs |
| `web/planner.js` | prompt builder shared by the page and the API |
| `geo.py`, `templates/page.html` | GEO files (robots, llms, ai json, feed, og.png, JSON-LD, FAQ) and the sub-page template |
| `web/install.sh` | one-line installer for the `panier` skill |
| `skills/panier/` | the installable skill (`SKILL.md` + dependency-free `panier.py`) |
| `functions/api/plan.js` | Pages Function: `GET` health, `POST` streams a menu from Claude |
| `functions/api/telemetry.js` | Pages Function: anonymous plan records → D1 |
| `functions/api/cart.js` | Pages Function: cart sync by key (KV), optional magic-link email via Resend |
| `functions/_lib/data.js` | shared: cached `deals.js` loader, IP hashing, KV rate counter |
| `schema.sql` | D1 tables |
| `wrangler.toml`, `package.json` | Pages config, `@anthropic-ai/sdk` + wrangler |
| `.github/workflows/refresh.yml` | cron: daily 07:30 Montréal + Thursdays 06:00/09:00/12:00; commits data + site |
| `site.toml` | site name/URL, sponsor, source, `plan_api`, `telemetry_api`, `product_images`, `super_resolution` |
| `household.toml` | default budget/people/staples; `artifact_url` (private preview) |
| `query.py`, `menu.py` | local CLI over the parquet history; chat digest for the `/epicerie` skill |

## Deploy (one-time, ~20 min)

1. **GitHub** — push this repo (public or private, both work with Actions):
   ```bash
   gh repo create panier-de-la-semaine --private --source . --push
   ```
   In *Settings → Actions → General*, allow workflows **read and write** permissions (the cron commits).
   Run *Refresh deals* once from the Actions tab to confirm it commits.

2. **Cloudflare Pages** — *Workers & Pages → Create → Pages → Connect to Git* → pick the repo.
   Build command: `npm ci` · Build output directory: `web` · Production branch: `main`.
   Then in the project's *Settings*:
   - *Variables and Secrets*: add secret `ANTHROPIC_API_KEY` (from console.anthropic.com).
     Optional vars: `PLAN_MODEL` (default `claude-opus-5`), `PLAN_EFFORT` (`medium`),
     `PLAN_PER_IP_HOURLY` (`5`), `PLAN_DAILY_CAP` (`300`).
   - *Bindings → KV namespace*: create `PLAN_KV` and bind it (rate limits and **cart sync** need it).
   - Optional: secret `RESEND_API_KEY` + var `MAIL_FROM` (a sender on a domain verified at resend.com)
     to enable "m'envoyer le lien de mon panier".
   - *Bindings → D1*: `npx wrangler d1 create panier`, apply `schema.sql` (see Telemetry), bind as `DB`.
   - *Custom domains*: add `panier.gestionvelora.com` (Cloudflare adds the CNAME if the zone is there;
     otherwise create `CNAME panier → <project>.pages.dev` at your DNS host).
   Every push from the cron triggers a redeploy (~1 min), so the site follows the data.

3. **`site.toml`** — set `url` to the final domain (it feeds canonical/sitemap/robots), then push.

4. **Search Console** — add the property, submit `https://panier.gestionvelora.com/sitemap.xml`.

### Cost of the planner

One plan ≈ 8k input + 1.5k output tokens. On `claude-opus-5` that is about **0,08 $ per plan**;
`claude-sonnet-5` ≈ 0,03 $; `claude-haiku-4-5` ≈ 0,015 $. With the default caps (5/IP/hour, 300/day)
the worst case is ≈ 24 $/day on Opus. Lower `PLAN_DAILY_CAP` or switch `PLAN_MODEL` in the Pages vars.

### Local dev

```bash
uv run --script scrape.py            # fresh snapshot
uv run --script web.py --no-refresh  # rebuild web/
npm install && npx wrangler pages dev web --compatibility-flags nodejs_compat   # http://localhost:8788
```
Put `ANTHROPIC_API_KEY=…` in `.dev.vars` (gitignored) to exercise the planner locally.

## Sponsor links

`site.toml → [sponsor]` drives the "Présenté par" strip, the footer, and the JSON-LD `sponsor`/`publisher`
— three do-follow links to gestionvelora.com. If the arrangement is a paid placement rather than
self-ownership, Google's guidelines ask for `rel="sponsored"` on those anchors (templates/index.html).
The V monogram is `web/sponsor-mark.webp` (from gestionvelora.com).

## Private preview (artifact) and the `/epicerie` skill

The claude.ai artifact (URL in `household.toml`) is a private copy of the same page whose planner runs
on the viewer's own Claude account; the `epicerie` Claude Code skill can plan in chat, edit
`household.toml`, and republish it. Once the public site is live the artifact is optional.
