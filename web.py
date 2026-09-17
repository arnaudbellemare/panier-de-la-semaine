# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0", "requests>=2.32", "pillow>=10", "numpy>=1.26", "torch>=2.2", "spandrel>=0.4"]
#
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
#
# [tool.uv.sources]
# torch = { index = "pytorch-cpu" }
# ///
"""
Export the current snapshot + household preferences to web/deals.js for the
published "Panier de la semaine" page (web/index.html). The page template is
static; only this data file changes week to week.

    uv run --script web.py            # refreshes the snapshot first if stale
    uv run --script web.py --no-refresh
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import math
import os
import re
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageFilter

from menu import (HOUSEHOLD, ROOT, flyer_week, latest_snapshot, load_deals,
                  load_household, per_100_value, refresh)
import geo

OUT = ROOT / "web" / "deals.js"
SITE_TOML = ROOT / "site.toml"
TEMPLATE = ROOT / "templates" / "index.html"
INDEX = ROOT / "web" / "index.html"
SITEMAP = ROOT / "web" / "sitemap.xml"
ATLAS = ROOT / "web" / "atlas.webp"
HQ_DIR = ROOT / "web" / "hq"      # 256 px per-image files for the large tiles (loaded lazily, only the few shown)
HQ_SIZE = 256
IMG_CACHE = ROOT / "data" / "images"
TILE, COLS = 160, 40  # atlas tiles; sources are 65 px, super-resolved 4× (Real-ESRGAN) then downscaled → crisp on retina
HQ_CACHE = ROOT / "data" / "images_hq"
MODEL_DIR = ROOT / "data" / "models"
SR_MODEL = "realesr-general-x4v3.pth"  # Real-ESRGAN "general v3" (compact, 5 MB, ~0.03 s/image on CPU)
SR_URL = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/" + SR_MODEL
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
log = logging.getLogger("web")
NON_FOOD = ["Soins du corps - Beauté", "Produits ménagers", "Produits pour les animaux",
            "Produits pour les bébés", "Contenants - Outils - Papiers", "Divers", "Bières - Vins"]


def fetch_images(urls: list[str]) -> dict[str, Path]:
    """Download product thumbnails we don't have yet into data/images (cached by filename)."""
    IMG_CACHE.mkdir(parents=True, exist_ok=True)
    have: dict[str, Path] = {}
    todo = []
    for u in urls:
        p = IMG_CACHE / u.rsplit("/", 1)[-1]
        (have.__setitem__(u, p) if p.exists() else todo.append((u, p)))
    if todo:
        log.info("fetching %d new thumbnails (%d cached)", len(todo), len(have))
        sess = requests.Session(); sess.headers["User-Agent"] = UA

        def get(item):
            u, p = item
            try:
                r = sess.get(u, timeout=20)
                if r.ok and r.content:
                    p.write_bytes(r.content); return u, p
            except requests.RequestException as e:
                log.debug("skip %s: %s", u, e)
            return u, None

        with ThreadPoolExecutor(max_workers=3) as ex:
            for u, p in ex.map(get, todo):
                if p: have[u] = p
    return have


def upscale_images(files: dict[str, Path], enabled: bool) -> dict[str, Path]:
    """4× super-resolution (Real-ESRGAN general-v3 via spandrel/torch, CPU) of the 65 px thumbnails into
    data/images_hq, cached by name. Real detail can't be recovered; this gives clean, sharp edges instead of blur."""
    if not enabled:
        return files
    HQ_CACHE.mkdir(parents=True, exist_ok=True)
    out, todo = {}, []
    for u, p in files.items():
        hq = HQ_CACHE / (p.stem + ".png")
        (out.__setitem__(u, hq) if hq.exists() else todo.append((u, p, hq)))
    if not todo:
        return out
    import numpy as np
    import torch
    from spandrel import ModelLoader
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model_path = MODEL_DIR / SR_MODEL
    if not model_path.exists():
        log.info("downloading %s", SR_MODEL)
        r = requests.get(SR_URL, timeout=180); r.raise_for_status(); model_path.write_bytes(r.content)
    torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    model = ModelLoader().load_from_file(str(model_path)).eval()
    log.info("super-resolving %d thumbnails (%d cached) …", len(todo), len(out))
    for i, (u, p, hq) in enumerate(todo, 1):
        try:
            im = Image.open(p).convert("RGBA"); bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
            t = torch.from_numpy(np.array(bg.convert("RGB"))).permute(2, 0, 1).float().div(255).unsqueeze(0)
            with torch.no_grad():
                up = model(t).squeeze(0).clamp(0, 1).mul(255).permute(1, 2, 0).byte().numpy()
            Image.fromarray(up).save(hq); out[u] = hq
        except Exception as e:
            log.debug("upscale failed %s: %s", p.name, e); out[u] = p
        if i % 250 == 0:
            log.info("  %d/%d", i, len(todo))
    return out


def write_hq_files(files: dict[str, Path], ordered: list[str]) -> list[str]:
    """One 256 px WebP per image in web/hq/<stem>.webp (stable names → little git churn); prune stale ones."""
    HQ_DIR.mkdir(parents=True, exist_ok=True)
    names, keep = [], set()
    for u in ordered:
        stem = Path(u.rsplit("/", 1)[-1]).stem
        names.append(stem); keep.add(stem + ".webp")
        out = HQ_DIR / (stem + ".webp")
        if out.exists() and out.stat().st_mtime >= files[u].stat().st_mtime:
            continue
        try:
            im = Image.open(files[u]).convert("RGBA"); bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
            bg.convert("RGB").resize((HQ_SIZE, HQ_SIZE), Image.LANCZOS).save(out, "WEBP", quality=82, method=4)
        except Exception as e:
            log.debug("hq failed %s: %s", u, e)
    for f in HQ_DIR.glob("*.webp"):
        if f.name not in keep:
            f.unlink()
    log.info("hq files: %d in %s", len(keep), HQ_DIR.name)
    return names


def build_atlas(urls: list[str], super_res: bool = True) -> tuple[dict[str, int], list[str]]:
    """Pack every thumbnail into web/atlas.webp; return (url -> tile index, tile index -> hq name)."""
    files = upscale_images(fetch_images(urls), super_res)
    ordered = [u for u in urls if u in files]
    rows = max(1, math.ceil(len(ordered) / COLS))
    sheet = Image.new("RGB", (COLS * TILE, rows * TILE), "white")
    index: dict[str, int] = {}
    for i, u in enumerate(ordered):
        try:
            im = Image.open(files[u]).convert("RGBA")
        except Exception as e:  # corrupt / unsupported file
            log.debug("bad image %s: %s", u, e); continue
        bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
        tile = bg.convert("RGB").resize((TILE, TILE), Image.LANCZOS)
        if TILE > im.width:  # only when super-resolution is off: smooth the upscale so it isn't blocky
            tile = tile.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
        sheet.paste(tile, ((i % COLS) * TILE, (i // COLS) * TILE))
        index[u] = i
    sheet.save(ATLAS, "WEBP", quality=78, method=4)
    log.info("atlas: %d tiles, %s bytes", len(index), f"{ATLAS.stat().st_size:,}")
    return index, write_hq_files(files, ordered)


def load_site() -> dict:
    with SITE_TOML.open("rb") as f:
        return tomllib.load(f)


def render_index(site: dict, snapshot: date, week: tuple, n_deals: int, extra: dict | None = None) -> None:
    """Fill the template's {{placeholders}} (SEO, sponsor, source, GEO blocks) and write web/index.html."""
    sp, src = site.get("sponsor", {}), site.get("source", {})
    url = site.get("url", "").rstrip("/")
    desc = site.get("description", "")
    if week[0] and week[1]:
        desc = f"{n_deals} spéciaux du {week[0]} au {week[1]}. " + desc
    values = {
        "name": site.get("name", "Panier de la semaine"), "url": url, "lang": site.get("lang", "fr-CA"),
        "description": desc, "snapshot": snapshot.isoformat(),
        "sponsor_name": sp.get("name", ""), "sponsor_url": sp.get("url", "#"), "sponsor_tagline": sp.get("tagline", ""),
        "sponsor_blurb": sp.get("blurb", ""), "sponsor_logo": sp.get("logo", ""),
        "source_name": src.get("name", "supermarches.ca"), "source_url": src.get("url", "https://supermarches.ca/"),
        **(extra or {}),
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    for k, v in values.items():
        html = html.replace("{{" + k + "}}", str(v).replace('"', "&quot;") if k == "description" else str(v))
    # claude.ai artifact copy: same page without the document wrapper (the viewer supplies it), everything inline
    body = html.split("<head>", 1)[1].replace("</head>\n<body>\n", "", 1).replace("</body>\n</html>", "", 1)
    (INDEX.parent / "artifact.html").write_text(body, encoding="utf-8")
    # site copy: CSS, icon sprite and app script as separate cacheable files → lean HTML (better text ratio, faster repeat visits)
    web = INDEX.parent
    m = re.search(r"<style>\n(.*?)</style>", html, re.S); (web / "styles.css").write_text(m.group(1), encoding="utf-8")
    html = html.replace(m.group(0), '<link rel="stylesheet" href="styles.css">')
    m = re.search(r"<!-- Lucide icons.*?<svg width=\"0\" height=\"0\"[^>]*>\n(.*?)\n</svg>", html, re.S)
    (web / "icons.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg">\n' + m.group(1) + "\n</svg>\n", encoding="utf-8")
    html = html.replace(m.group(0), "").replace('href="#i-', 'href="icons.svg#i-')
    m = re.search(r"<script type=\"module\">\n(.*?)</script>", html, re.S)
    (web / "app.js").write_text(m.group(1).replace("href=\"#i-", "href=\"icons.svg#i-"), encoding="utf-8")
    html = html.replace(m.group(0), '<script type="module" src="app.js"></script>')
    INDEX.write_text(html, encoding="utf-8")
    entries = [("", "daily", "1.0"), ("actualites/", "weekly", "0.7"), ("services/", "monthly", "0.6"), ("a-propos/", "monthly", "0.5"),
               ("prix/", "monthly", "0.4"), ("contact/", "monthly", "0.4")]
    SITEMAP.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{url}/{p}</loc><lastmod>{snapshot.isoformat()}</lastmod><changefreq>{c}</changefreq><priority>{pr}</priority></url>\n" for p, c, pr in entries)
        + "</urlset>\n", encoding="utf-8")


def export(snapshot: date) -> Path:
    site = load_site()
    df = load_deals(snapshot).sort(["category", "unit_price"], nulls_last=True)
    start, end = flyer_week(df)
    if site.get("product_images", True):
        atlas, hq_names = build_atlas(df["image_url"].drop_nulls().unique().sort().to_list(), site.get("super_resolution", True))
    else:
        atlas, hq_names = {}, []
        ATLAS.unlink(missing_ok=True)
    flyers = {r["store"]: r["flyer_url"] for r in
              df.select("store", "flyer_url").drop_nulls().unique(subset=["store"]).iter_rows(named=True)}
    rows = []
    for r in df.iter_rows(named=True):
        p100 = per_100_value(r["unit_price"], r["unit"], r["format"], r["price_per_kg"])
        brand = r["brand"] if r["brand"] != "---" else ""
        note = r["note"] or ""
        if brand and note.startswith(brand):  # the sub-line usually repeats the brand
            note = note[len(brand):].lstrip(" |")
        rows.append([
            r["deal_id"], r["description"], note, brand,
            r["format"] if r["format"] != "---" else "", r["price_raw"], r["price"], r["qty"], r["unit"],
            r["unit_price"], r["price_per_kg"], r["alt_single_price"],
            p100[0] if p100 else None, p100[1] if p100 else None,
            r["start_date"].isoformat() if r["start_date"] else None,
            r["end_date"].isoformat() if r["end_date"] else None,
            r["store"], r["category"], atlas.get(r["image_url"]),
        ])
    hh = load_household()
    logos = {}  # retailer logos (assets/stores/<key>.webp) embedded as data URIs
    for f in sorted((ROOT / "assets" / "stores").glob("*.webp")):
        logos[f.stem] = "data:image/webp;base64," + base64.b64encode(f.read_bytes()).decode()
    payload = {
        "snapshot": snapshot.isoformat(),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "week": [start.isoformat() if start else None, end.isoformat() if end else None],
        "non_food": NON_FOOD,
        "atlas": {"file": ATLAS.name, "tile": TILE, "cols": COLS, "count": len(atlas), "hq": HQ_DIR.name, "hq_size": HQ_SIZE, "names": hq_names} if atlas else None,
        "flyers": flyers,
        "logos": logos,
        "site": {"name": site.get("name"), "url": site.get("url"), "plan_api": site.get("plan_api", ""),
                 "telemetry_api": site.get("telemetry_api", ""), "cart_api": site.get("cart_api", ""),
                 "sponsor": site.get("sponsor", {}), "source": site.get("source", {})},
        "household": {k: hh.get(k) for k in
                      ("people", "budget", "meals", "diet", "avoid", "likes", "staples", "stores")},
        "columns": ["id", "desc", "note", "brand", "fmt", "raw", "price", "qty", "unit", "unit_price",
                    "per_kg", "alt", "p100", "p100u", "start", "end", "store", "cat", "img"],
        "deals": rows,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("window.EPICERIE = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n",
                   encoding="utf-8")
    week = (start.isoformat() if start else None, end.isoformat() if end else None)
    extra = geo.build_all(ROOT / "web", site, snapshot, df, week, ROOT / "data" / "deals", MODEL_DIR)
    render_index(site, snapshot, week, df.height, extra)
    skill_out = ROOT / "web" / "skill"; skill_out.mkdir(exist_ok=True)
    for f in (ROOT / "skills" / "panier").iterdir():  # the installable skill is served by the site
        (skill_out / f.name).write_bytes(f.read_bytes())
    return OUT


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--refresh", action="store_true")
    g.add_argument("--no-refresh", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)

    snap = latest_snapshot()
    if a.refresh or (snap != date.today() and not a.no_refresh):
        refresh()
        snap = latest_snapshot()
    if snap is None:
        print("no snapshot; run scrape.py", file=sys.stderr)
        return 1
    out = export(snap)
    print(f"wrote {out} ({out.stat().st_size:,} bytes), {INDEX.name}, {SITEMAP.name} for snapshot {snap}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
