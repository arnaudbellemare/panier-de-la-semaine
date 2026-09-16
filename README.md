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
most exposed part); prices themselves are facts. The site attributes and links to supermarches.ca and
to every retailer's official flyer in the footer.

## Layout

| Path | What |
|---|---|
| `scrape.py` | fetches every category page → `data/deals/snapshot_date=YYYY-MM-DD/deals.parquet` (+ `reports/latest.{md,csv}`) |
| `web.py` | builds the site: `web/deals.js` (deals + household + site config), `web/atlas.webp` (thumbnail sprite), renders `templates/index.html` → `web/index.html`, `web/sitemap.xml` |
| `templates/index.html` | the page template (`{{placeholders}}` from `site.toml`) |
| `web/planner.js` | prompt builder shared by the page and the API |
| `web/_headers`, `web/robots.txt` | Cloudflare Pages headers, robots |
| `functions/api/plan.js` | Cloudflare Pages Function: `GET` health, `POST` streams a plan from Claude |
| `wrangler.toml`, `package.json` | Pages config, `@anthropic-ai/sdk` + wrangler |
| `.github/workflows/refresh.yml` | cron: daily 07:30 Montréal + Thursdays 06:00/09:00/12:00 (flyer rollover); commits data + site |
| `site.toml` | site name/URL, sponsor, source, `plan_api`, `product_images` |
| `household.toml` | default budget/people/staples for the planner; `stores`; `artifact_url` (private preview) |
| `query.py`, `menu.py` | local CLI over the parquet history; chat digest for the `/epicerie` skill |
| `scripts/install-launchd.sh` | local daily scrape on the Mac (optional once Actions runs) |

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
   - *Bindings → KV namespace*: create `PLAN_KV` and bind it (rate limits are skipped without it).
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
Drop `web/velora-logo.png` to show the logo in the strip.

## Private preview (artifact) and the `/epicerie` skill

The claude.ai artifact (URL in `household.toml`) is a private copy of the same page whose planner runs
on the viewer's own Claude account; the `epicerie` Claude Code skill can plan in chat, edit
`household.toml`, and republish it. Once the public site is live the artifact is optional.
