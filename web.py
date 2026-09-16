# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0", "requests>=2.32", "pillow>=10", "opencv-contrib-python-headless>=4.9", "numpy>=1.26"]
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
import json
import logging
import math
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageFilter

from menu import (HOUSEHOLD, ROOT, flyer_week, latest_snapshot, load_deals,
                  load_household, per_100_value, refresh)

OUT = ROOT / "web" / "deals.js"
SITE_TOML = ROOT / "site.toml"
TEMPLATE = ROOT / "templates" / "index.html"
INDEX = ROOT / "web" / "index.html"
SITEMAP = ROOT / "web" / "sitemap.xml"
ATLAS = ROOT / "web" / "atlas.webp"
IMG_CACHE = ROOT / "data" / "images"
TILE, COLS = 160, 40  # atlas tiles; sources are 65 px, super-resolved 4× (EDSR) then downscaled → crisp on retina
HQ_CACHE = ROOT / "data" / "images_hq"
MODEL_DIR = ROOT / "data" / "models"
EDSR_URL = "https://github.com/Saafke/EDSR_Tensorflow/raw/master/models/EDSR_x4.pb"  # 38 MB, downloaded once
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
    """4× super-resolution (OpenCV EDSR) of the 65 px thumbnails into data/images_hq, cached by name.
    Real detail can't be invented, but EDSR gives clean edges instead of blur or blockiness."""
    if not enabled:
        return files
    import cv2
    import numpy as np
    HQ_CACHE.mkdir(parents=True, exist_ok=True)
    out, todo = {}, []
    for u, p in files.items():
        hq = HQ_CACHE / (p.stem + ".png")
        (out.__setitem__(u, hq) if hq.exists() else todo.append((u, p, hq)))
    if not todo:
        return out
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model = MODEL_DIR / "EDSR_x4.pb"
    if not model.exists():
        log.info("downloading EDSR x4 model")
        r = requests.get(EDSR_URL, timeout=180); r.raise_for_status(); model.write_bytes(r.content)
    sr = cv2.dnn_superres.DnnSuperResImpl_create(); sr.readModel(str(model)); sr.setModel("edsr", 4)
    log.info("super-resolving %d thumbnails (%d cached) …", len(todo), len(out))
    for i, (u, p, hq) in enumerate(todo, 1):
        try:
            im = Image.open(p).convert("RGBA"); bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
            arr = cv2.cvtColor(np.array(bg.convert("RGB")), cv2.COLOR_RGB2BGR)
            cv2.imwrite(str(hq), sr.upsample(arr)); out[u] = hq
        except Exception as e:
            log.debug("upscale failed %s: %s", p.name, e); out[u] = p
        if i % 250 == 0:
            log.info("  %d/%d", i, len(todo))
    return out


def build_atlas(urls: list[str], super_res: bool = True) -> dict[str, int]:
    """Pack every thumbnail into web/atlas.webp; return url -> tile index."""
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
    return index


def load_site() -> dict:
    with SITE_TOML.open("rb") as f:
        return tomllib.load(f)


def render_index(site: dict, snapshot: date, week: tuple, n_deals: int) -> None:
    """Fill the template's {{placeholders}} (SEO, sponsor, source) and write web/index.html."""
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
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    for k, v in values.items():
        html = html.replace("{{" + k + "}}", str(v).replace('"', "&quot;") if k == "description" else str(v))
    INDEX.write_text(html, encoding="utf-8")
    SITEMAP.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{url}/</loc><lastmod>{snapshot.isoformat()}</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>\n"
        "</urlset>\n", encoding="utf-8")


def export(snapshot: date) -> Path:
    site = load_site()
    df = load_deals(snapshot).sort(["category", "unit_price"], nulls_last=True)
    start, end = flyer_week(df)
    if site.get("product_images", True):
        atlas = build_atlas(df["image_url"].drop_nulls().unique().sort().to_list(), site.get("super_resolution", True))
    else:
        atlas = {}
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
    payload = {
        "snapshot": snapshot.isoformat(),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "week": [start.isoformat() if start else None, end.isoformat() if end else None],
        "non_food": NON_FOOD,
        "atlas": {"file": ATLAS.name, "tile": TILE, "cols": COLS, "count": len(atlas)} if atlas else None,
        "flyers": flyers,
        "site": {"name": site.get("name"), "url": site.get("url"), "plan_api": site.get("plan_api", ""),
                 "telemetry_api": site.get("telemetry_api", ""),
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
    render_index(site, snapshot, (start.isoformat() if start else None, end.isoformat() if end else None), df.height)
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
