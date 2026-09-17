# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0", "requests>=2.32", "pillow>=10", "numpy>=1.26", "torch>=2.2", "torchvision>=0.17", "spandrel>=0.4"]
#
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
#
# [tool.uv.sources]
# torch = { index = "pytorch-cpu" }
# torchvision = { index = "pytorch-cpu" }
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
import hashlib
import io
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

import polars as pl

from menu import (CATEGORY_ORDER, HOUSEHOLD, ROOT, flyer_week, latest_snapshot, load_deals,
                  load_household, per_100_value, refresh)
import geo

OUT = ROOT / "web" / "deals.js"
SITE_TOML = ROOT / "site.toml"
TEMPLATE = ROOT / "templates" / "index.html"
INDEX = ROOT / "web" / "index.html"
SITEMAP = ROOT / "web" / "sitemap.xml"
FAVICON_DATA_URI = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'%3E%3Cpath d='M9 21h30l-3 19a3 3 0 0 1-3 2.5H15A3 3 0 0 1 12 40z' "
                    "fill='%23F8BB2C'/%3E%3Cpath d='M17 21c0-6 14-6 14 0' fill='none' stroke='%23D5981A' stroke-width='2.4' stroke-linecap='round'/%3E%3Ccircle cx='30' cy='16' r='6.5' "
                    "fill='%23F28C28'/%3E%3Cpath d='M13 18c-3-7 2-13 9-12-1 6-4 10-9 12z' fill='%235FAA4F'/%3E%3C/svg%3E")
ATLAS_DIR = ROOT / "web"           # sheets: web/atlas-<n>.<hash>.webp (content-hashed → cached forever by browsers/CDN)
SHEET_ROWS = 6                     # 6 × COLS = 240 tiles per sheet ≈ the default view (10 per aisle), so most visits load one sheet
HQ_DIR = ROOT / "web" / "hq"      # 256 px per-image files for the large tiles (loaded lazily, only the few shown)
HQ_SIZE = 256
IMG_CACHE = ROOT / "data" / "images"
TILE, COLS = 160, 40  # atlas tiles (SHEET_ROWS rows per sheet); sources are 65 px, super-resolved 4× (Real-ESRGAN) then downscaled → crisp on retina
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


MATCHES = ROOT / "data" / "image_matches.json"
OFF_IMG = ROOT / "data" / "images_off"
REAL_MARK = ROOT / "data" / "hq_real.json"
OFF_PHOTOS = False  # set from site.toml → off_photos


def clean_photo(path: Path) -> "Image.Image | None":
    """A real product photo, if its background is uniform enough: knocked out (relative to the border colour),
    cropped, padded to a square. Busy backgrounds return None so the storefront stays consistent."""
    import numpy as np
    from collections import deque
    im = Image.open(path).convert("RGB")
    if max(im.size) > 900:
        im.thumbnail((900, 900), Image.LANCZOS)
    a = np.array(im).astype(int); h, w = a.shape[:2]; m = max(4, int(min(h, w) * 0.05))
    border = np.concatenate([a[:m].reshape(-1, 3), a[-m:].reshape(-1, 3), a[:, :m].reshape(-1, 3), a[:, -m:].reshape(-1, 3)])
    med = np.median(border, axis=0)
    if np.abs(border - med).mean() > 14 or med.mean() < 150:   # only studio-like shots: uniform light background
        return None
    close = (np.abs(a - med).sum(axis=2) < 110)
    seen = np.zeros((h, w), bool); q = deque()
    for y in range(h):
        for x in (0, w - 1):
            if close[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    for x in range(w):
        for y in (0, h - 1):
            if close[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and close[ny, nx] and not seen[ny, nx]: seen[ny, nx] = True; q.append((ny, nx))
    if seen.mean() < 0.08 or seen.mean() > 0.97:  # no background found, or nothing but background
        return None
    rgba = np.dstack([a.astype(np.uint8), np.where(seen, 0, 255).astype(np.uint8)])
    out = Image.fromarray(rgba, "RGBA"); out = out.crop(out.getbbox())
    side = int(max(out.size) * 1.12); sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(out, ((side - out.width) // 2, (side - out.height) // 2))
    return sq


def real_photos(files: dict[str, Path]) -> dict[str, Path]:
    """For products matched to an Open Food Facts photo, put the cleaned photo in the HQ cache (data/images_hq/<stem>.png)
    in place of the super-resolved thumbnail. Tracks which stems are real so a later match replaces an upscale."""
    if not MATCHES.exists():
        return {}
    matches = json.loads(MATCHES.read_text(encoding="utf-8"))
    real = set(json.loads(REAL_MARK.read_text(encoding="utf-8"))) if REAL_MARK.exists() else set()
    HQ_CACHE.mkdir(parents=True, exist_ok=True)
    out, n_new, n_busy = {}, 0, 0
    for u, p in files.items():
        stem = p.stem; m = matches.get(stem)
        if not m or not m.get("file"):
            continue
        hq = HQ_CACHE / (stem + ".png")
        if stem in real and hq.exists():
            out[u] = hq; continue
        src = OFF_IMG / m["file"]
        if not src.exists():
            continue
        try:
            im = clean_photo(src)
        except Exception as e:
            log.debug("photo %s: %s", src.name, e); im = None
        if im is None:
            n_busy += 1; continue
        bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im); bg.convert("RGB").save(hq, "PNG")
        real.add(stem); out[u] = hq; n_new += 1
    REAL_MARK.write_text(json.dumps(sorted(real)), encoding="utf-8")
    log.info("real photos: %d in use (%d new, %d rejected for busy background)", len(out), n_new, n_busy)
    return out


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


def build_atlas(urls: list[str], super_res: bool = True) -> tuple[dict[str, int], list[str], list[str]]:
    """Pack every thumbnail into web/atlas-<n>.<hash>.webp sheets of SHEET_ROWS × COLS tiles, in the order given
    (most-likely-shown first, so the first sheet covers the default view); return (url -> tile index, tile index -> hq name, sheet files)."""
    fetched = fetch_images(urls)
    real = real_photos(fetched) if OFF_PHOTOS else {} # matched products: real photo in the HQ cache (off by default: crowd photos are uneven)
    files = upscale_images(fetched, super_res)        # everyone else: super-resolved thumbnail
    files.update(real)
    ordered = [u for u in urls if u in files]
    per = SHEET_ROWS * COLS
    for old in ATLAS_DIR.glob("atlas*.webp"):
        old.unlink()
    index: dict[str, int] = {}
    sheets: list[str] = []
    total = 0
    for n in range(0, len(ordered), per):
        chunk = ordered[n:n + per]
        sheet = Image.new("RGB", (COLS * TILE, math.ceil(len(chunk) / COLS) * TILE), "white")
        for j, u in enumerate(chunk):
            try:
                im = Image.open(files[u]).convert("RGBA")
            except Exception as e:  # corrupt / unsupported file
                log.debug("bad image %s: %s", u, e); continue
            bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
            tile = bg.convert("RGB").resize((TILE, TILE), Image.LANCZOS)
            if TILE > im.width:  # only when super-resolution is off: smooth the upscale so it isn't blocky
                tile = tile.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
            sheet.paste(tile, ((j % COLS) * TILE, (j // COLS) * TILE))
            index[u] = n + j
        buf = io.BytesIO(); sheet.save(buf, "WEBP", quality=78, method=4)
        data = buf.getvalue()
        name = f"atlas-{n // per}.{hashlib.sha1(data).hexdigest()[:10]}.webp"
        (ATLAS_DIR / name).write_bytes(data)
        sheets.append(name); total += len(data)
    log.info("atlas: %d tiles in %d sheets, %s bytes", len(index), len(sheets), f"{total:,}")
    return index, write_hq_files(files, ordered), sheets


def load_site() -> dict:
    with SITE_TOML.open("rb") as f:
        return tomllib.load(f)


def knockout_white(im: "Image.Image") -> "Image.Image":
    """Make a white studio background transparent: flood fill near-white pixels connected to the border,
    soften the cut edge, crop to content. Interior whites (highlights, labels) are preserved."""
    import numpy as np
    from collections import deque
    a = np.array(im.convert("RGBA")); h, w = a.shape[:2]
    white = (a[:, :, :3] >= 240).all(axis=2) | (a[:, :, 3] == 0)
    seen = np.zeros((h, w), bool); q = deque()
    for y in range(h):
        for x in (0, w - 1):
            if white[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    for x in range(w):
        for y in (0, h - 1):
            if white[y, x] and not seen[y, x]: seen[y, x] = True; q.append((y, x))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and white[ny, nx] and not seen[ny, nx]: seen[ny, nx] = True; q.append((ny, nx))
    a[seen, 3] = 0
    soft = (a[:, :, :3] >= 225).all(axis=2) & ~seen
    ys, xs = np.where(soft)
    for y, x in zip(ys, xs):
        if any(0 <= y + dy < h and 0 <= x + dx < w and seen[y + dy, x + dx] for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1))):
            a[y, x, 3] = 110
    # studio shadow: low-saturation light pixels *connected to the background* become a translucent dark shadow
    rgb = a[:, :, :3].astype(int); lum = rgb.mean(axis=2); sat = rgb.max(axis=2) - rgb.min(axis=2)
    cand = ~seen & (sat < 48) & (lum > 90)
    sh = np.zeros((h, w), bool); q = deque()
    ys, xs = np.where(seen)
    for y, x in zip(ys, xs):
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and cand[ny, nx] and not sh[ny, nx]: sh[ny, nx] = True; q.append((ny, nx))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and cand[ny, nx] and not sh[ny, nx]: sh[ny, nx] = True; q.append((ny, nx))
    alpha = np.clip((255 - lum) * 1.6, 0, 200).astype(np.uint8)
    a[sh, 3] = alpha[sh]; a[sh, 0] = 40; a[sh, 1] = 45; a[sh, 2] = 52
    out = Image.fromarray(a, "RGBA")
    return out.crop(out.getbbox() or (0, 0, w, h))


def asset_webp(stem: str, out_name: str, max_w: int, quality: int = 88) -> Path | None:
    """assets/<stem>.(png|jpg|webp) → web/<out_name> (transparent WebP), rebuilt when the source changes."""
    src = next((f for f in (ROOT / "assets").glob(stem + ".*") if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")), None)
    if not src:
        return None
    out = ROOT / "web" / out_name
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        im = Image.open(src).convert("RGBA")
        if im.width > max_w:
            im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
        im = knockout_white(im)
        im.save(out, "WEBP", quality=quality, method=6)
        log.info("asset: %s → %s (%dx%d)", src.name, out_name, im.width, im.height)
    return out


def hero_illustration(lang: str = "fr") -> str:
    """Banner picture: assets/hero-basket.* (photo) else the flat SVG drawing."""
    if asset_webp("hero-basket", "hero-basket.webp", 1400):
        alt = "Grocery basket full of fruits, vegetables, bread and milk" if lang == "en" else "Panier d\'épicerie rempli de fruits, légumes, pain et lait"
        return f'        <img class="illus" src="hero-basket.webp" alt="{alt}" width="920" height="720" fetchpriority="high">'
    return (ROOT / "templates" / "hero-fallback.svg.html").read_text(encoding="utf-8")


def brand_mark(site_url: str) -> tuple[str, str]:
    """(brand image markup, <head> icon links): assets/logo-basket.* (3-D basket) else the inline SVG mark.
    Icons: favicon.ico (16/32/48, what Google and old browsers fetch), sized PNGs (192 = 4 × 48, Google's rule),
    an Apple touch icon on a solid background (iOS drops alpha to black) and a web manifest for Android."""
    base = site_url.rstrip("/")
    if not asset_webp("logo-basket", "logo-basket.webp", 512, quality=90):
        return (ROOT / "templates" / "brand-fallback.svg.html").read_text(encoding="utf-8").strip(), f'<link rel="icon" href="{FAVICON_DATA_URI}">'
    web = ROOT / "web"
    im = Image.open(web / "logo-basket.webp").convert("RGBA")
    side = max(im.size); sq = Image.new("RGBA", (side, side), (0, 0, 0, 0)); sq.alpha_composite(im, ((side - im.width) // 2, side - im.height))
    for n in (32, 192, 512):
        sq.resize((n, n), Image.LANCZOS).save(web / f"favicon-{n}.png", "PNG", optimize=True)
    sq.resize((48, 48), Image.LANCZOS).save(web / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    touch = Image.new("RGBA", (180, 180), "#FFFFFF"); touch.alpha_composite(sq.resize((150, 150), Image.LANCZOS), (15, 18))
    touch.convert("RGB").save(web / "apple-touch-icon.png", "PNG", optimize=True)
    (web / "favicon-180.png").unlink(missing_ok=True)
    (web / "site.webmanifest").write_text(json.dumps({
        "name": "Panier de la semaine", "short_name": "Panier", "lang": "fr-CA", "start_url": "/", "display": "standalone",
        "background_color": "#C8D3DB", "theme_color": "#F8BB2C",
        "icons": [{"src": "/favicon-192.png", "sizes": "192x192", "type": "image/png"}, {"src": "/favicon-512.png", "sizes": "512x512", "type": "image/png"}],
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    icons = "\n".join([
        f'<link rel="icon" href="{base}/favicon.ico" sizes="48x48">',
        f'<link rel="icon" href="{base}/favicon-32.png" sizes="32x32" type="image/png">',
        f'<link rel="icon" href="{base}/favicon-192.png" sizes="192x192" type="image/png">',
        f'<link rel="apple-touch-icon" href="{base}/apple-touch-icon.png" sizes="180x180">',
        f'<link rel="manifest" href="{base}/site.webmanifest">',
        '<meta name="theme-color" content="#F8BB2C">',
    ])
    return '<img class="mark" src="logo-basket.webp" alt="" width="44" height="44">', icons


LANGS = {
    "fr": {"code": "fr-CA", "og_locale": "fr_CA", "path": "", "og_image": "og.png", "alt": "en", "alt_title": "English version"},
    "en": {"code": "en-CA", "og_locale": "en_CA", "path": "en/", "og_image": "og-en.png", "alt": "fr", "alt_title": "Version française"},
}
SITE_ASSETS = ("styles.css", "app.js", "deals.js", "deals-en.js", "planner.js", "hero-basket.webp", "logo-basket.webp", "sponsor-mark.webp")


def stamp(text: str) -> str:
    """Content hash for a cache-busting ?v=: shared assets are cached an hour, a UI fix must still reach phones on the next load."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def absolutize(html: str, lang: str) -> str:
    """Site copies reference shared assets from the root, so /en/ can use the same CSS, sprite, data and photos."""
    for a in SITE_ASSETS:
        html = html.replace(f'src="{a}"', f'src="/{a}"').replace(f'href="{a}"', f'href="/{a}"')
    planner = stamp((INDEX.parent / "planner.js").read_text(encoding="utf-8"))
    return html.replace('from "./planner.js"', f'from "/planner.js?v={planner}"')


def render_index(site: dict, snapshot: date, week: tuple, n_deals: int, extra: dict | None = None, lang: str = "fr") -> None:
    """Fill the template's {{placeholders}} (SEO, sponsor, GEO blocks) and write web/index.html (fr) or web/en/index.html (en).
    The French page also yields the claude.ai artifact copy and the shared styles.css / icons.svg."""
    from i18n import CAT_LABELS_EN, check_english, translate
    L = LANGS[lang]; sp = site.get("sponsor", {})
    url = site.get("url", "").rstrip("/")
    desc = geo.text(site, "description", lang)
    if week[0] and week[1]:
        desc = (f"{n_deals} deals from {week[0]} to {week[1]}. " if lang == "en" else f"{n_deals} spéciaux du {week[0]} au {week[1]}. ") + desc
    values = {
        "name": site.get("name", "Panier de la semaine"), "url": url, "lang": L["code"], "path": L["path"], "og_locale": L["og_locale"], "og_image": L["og_image"],
        "alt_href": f"{url}/{LANGS[L['alt']]['path']}", "alt_lang": L["alt"], "alt_label": L["alt"].upper(), "alt_title": L["alt_title"],
        "cat_labels": json.dumps(CAT_LABELS_EN if lang == "en" else {}, ensure_ascii=False),
        "description": desc, "snapshot": snapshot.isoformat(),
        "sponsor_name": sp.get("name", ""), "sponsor_url": sp.get("url", "#"), "sponsor_tagline": geo.text(site, "tagline", lang),
        "sponsor_blurb": geo.text(site, "blurb", lang), "sponsor_logo": sp.get("logo", ""),
        **(extra or {}),
    }
    html = translate(TEMPLATE.read_text(encoding="utf-8"), lang)
    if lang == "en":  # before the placeholders: product data (best deal, stores) is French by nature, the UI must not be
        check_english(html, "web/en/index.html")
    for k, v in values.items():
        html = html.replace("{{" + k + "}}", str(v).replace('"', "&quot;") if k == "description" else str(v))
    web = INDEX.parent
    if lang == "fr":
        # claude.ai artifact copy: same page without the document wrapper (the viewer supplies it), everything inline, relative paths
        body = html.split("<head>", 1)[1].replace("</head>\n<body>\n", "", 1).replace("</body>\n</html>", "", 1).replace("{{root}}", "")
        (web / "artifact.html").write_text(body, encoding="utf-8")
    # site copy: CSS and app script as separate cacheable files (content-stamped URLs) → lean HTML, instant updates on repeat visits.
    # The icon sprite stays inline: <use> on an external file is one fetch, one cache and one browser quirk too many (phones
    # showed empty aisle cards and menu rows for an hour after a build); the 10 KB of <symbol>s cost nothing gzipped.
    html = html.replace("{{root}}", "/")
    out_dir = web / L["path"] if L["path"] else web
    out_dir.mkdir(parents=True, exist_ok=True)
    m = re.search(r"<style>\n(.*?)</style>", html, re.S)
    if lang == "fr":
        (web / "styles.css").write_text(m.group(1), encoding="utf-8")
    html = html.replace(m.group(0), f'<link rel="stylesheet" href="/styles.css?v={stamp(m.group(1))}">')
    m = re.search(r"<!-- Lucide icons.*?<svg width=\"0\" height=\"0\"[^>]*>\n(.*?)\n</svg>", html, re.S)
    if lang == "fr":  # still published for pages cached before the sprite went back inline (their app.js points at it)
        (web / "icons.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg">\n' + m.group(1) + "\n</svg>\n", encoding="utf-8")
    m = re.search(r"<script type=\"module\">\n(.*?)</script>", html, re.S)
    app = absolutize(m.group(1), lang)
    (out_dir / "app.js").write_text(app, encoding="utf-8")
    html = html.replace(m.group(0), f'<script type="module" src="/{L["path"]}app.js?v={stamp(app)}"></script>')
    html = absolutize(html, lang)
    if '<symbol id="i-' not in html or 'href="#i-' not in html or 'href="#i-' not in app:
        raise SystemExit(f"{out_dir}: the icon sprite must be inline and every <use> must point at it")
    (out_dir / "index.html").write_text(html, encoding="utf-8")


def write_sitemap(site: dict, snapshot: date) -> None:
    """Both languages, each URL pointing at its twin (hreflang), as Google asks for multilingual sites."""
    url = site.get("url", "").rstrip("/")
    entries = [("", "daily", "1.0"), ("news", "weekly", "0.7"), ("services", "monthly", "0.6"), ("about", "monthly", "0.5"),
               ("pricing", "monthly", "0.4"), ("contact", "monthly", "0.4")]
    def loc(lang, key): return f"{url}/{geo.LANG_PATH[lang] if not key else geo.SLUGS[lang][key]}"
    rows = []
    for key, c, pr in entries:
        for lang in ("fr", "en"):
            alts = "".join(f'<xhtml:link rel="alternate" hreflang="{code}" href="{loc(l, key)}"/>' for l, code in (("fr", "fr-CA"), ("en", "en-CA"))) + \
                   f'<xhtml:link rel="alternate" hreflang="x-default" href="{loc("fr", key)}"/>'
            rows.append(f"  <url><loc>{loc(lang, key)}</loc>{alts}<lastmod>{snapshot.isoformat()}</lastmod><changefreq>{c}</changefreq><priority>{pr}</priority></url>\n")
    SITEMAP.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
                       + "".join(rows) + "</urlset>\n", encoding="utf-8")


def image_priority(df: pl.DataFrame) -> list[str]:
    """Image URLs ordered as the page is most likely to show them: rank within the aisle by unit price (the default
    sort), interleaved across aisles, so the first SHEET_ROWS × COLS tiles are the ones the default view renders."""
    ranked = (df.drop_nulls("image_url")
                .with_columns(pl.col("unit_price").fill_null(1e9).rank("ordinal").over("category").alias("_rank"))
                .group_by("image_url").agg(pl.col("_rank").min(), pl.col("category").first())
                .with_columns(pl.col("category").map_elements(lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99, return_dtype=pl.Int64).alias("_cat"))
                .sort(["_rank", "_cat", "image_url"]))
    return ranked["image_url"].to_list()


UPSTREAM_HOSTS = ("supermarches.ca",)  # the flyer aggregator the scraper reads; the site must never link to or cite it


def check_no_upstream_refs(web: Path) -> None:
    """Fail the build if any crawlable file (HTML, text, JSON, XML, feed, skill) mentions an upstream host:
    SEO/GEO signals from this site go only to rabaisepicerie.com and gestionvelora.com."""
    bad = []
    for f in web.rglob("*"):
        if f.suffix in {".html", ".txt", ".json", ".xml", ".md", ".sh", ".webmanifest"} and f.is_file():
            text = f.read_text(encoding="utf-8", errors="ignore").lower()
            bad += [f"{f.relative_to(web)}: {h}" for h in UPSTREAM_HOSTS if h in text]
    if bad:
        raise SystemExit("upstream host referenced in crawlable output, fix the template/geo text:\n  " + "\n  ".join(bad))


def export(snapshot: date) -> Path:
    site = load_site()
    global OFF_PHOTOS; OFF_PHOTOS = bool(site.get("off_photos", False))
    df = load_deals(snapshot).sort(["category", "unit_price"], nulls_last=True)
    start, end = flyer_week(df)
    if site.get("product_images", True):
        atlas, hq_names, sheets = build_atlas(image_priority(df), site.get("super_resolution", True))
    else:
        atlas, hq_names, sheets = {}, [], []
        for old in ATLAS_DIR.glob("atlas*.webp"):
            old.unlink()
    flyers = {r["store"]: r["flyer_url"] for r in
              df.select("store", "flyer_url").drop_nulls().unique(subset=["store"]).iter_rows(named=True)}
    import translate as tr
    en_cache = tr.load_cache()  # data/translations/fr-en.json, filled by translate.py in the daily job
    rows, en_desc, en_note = [], [], []
    for r in df.iter_rows(named=True):
        p100 = per_100_value(r["unit_price"], r["unit"], r["format"], r["price_per_kg"])
        brand = r["brand"] if r["brand"] != "---" else ""
        note = tr.page_note(r["note"], r["brand"])
        en_desc.append(en_cache.get((r["description"] or "").strip()))
        segs = [(m, en_cache.get(t, t)) for m, t in tr.note_segments(note)]
        en_note.append(" | ".join(m + t for m, t in segs) if any(en_cache.get(t) for _, t in tr.note_segments(note)) else None)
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
        "atlas": {"files": sheets, "per": SHEET_ROWS * COLS, "tile": TILE, "cols": COLS, "count": len(atlas), "hq": HQ_DIR.name, "hq_size": HQ_SIZE, "names": hq_names} if atlas else None,
        "flyers": flyers,
        "logos": logos,
        "site": {"name": site.get("name"), "url": site.get("url"), "plan_api": site.get("plan_api", ""),
                 "telemetry_api": site.get("telemetry_api", ""), "cart_api": site.get("cart_api", ""),
                 "sponsor": site.get("sponsor", {})},
        "household": {k: hh.get(k) for k in
                      ("people", "budget", "meals", "diet", "avoid", "likes", "staples", "stores")},
        "columns": ["id", "desc", "note", "brand", "fmt", "raw", "price", "qty", "unit", "unit_price",
                    "per_kg", "alt", "p100", "p100u", "start", "end", "store", "cat", "img"],
        "deals": rows,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("window.EPICERIE = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n",
                   encoding="utf-8")
    # English product names, aligned with payload.deals; only the /en/ page loads it
    (OUT.parent / "deals-en.js").write_text("window.EPICERIE_EN = " + json.dumps({"desc": en_desc, "note": en_note}, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    log.info("deals-en.js: %d / %d names translated", sum(1 for x in en_desc if x), len(en_desc))
    week = (start.isoformat() if start else None, end.isoformat() if end else None)
    mark, icons = brand_mark(site.get("url", ""))
    geo.PAGE_EXTRA = {"brand_mark": mark.replace('src="logo-basket.webp"', f'src="{site.get("url", "").rstrip("/")}/logo-basket.webp"'), "icons": icons}
    for lang in ("fr", "en"):
        hero = hero_illustration(lang)
        extra = geo.build_all(ROOT / "web", site, snapshot, df, week, ROOT / "data" / "deals", MODEL_DIR, lang)
        extra["hero_illus"] = hero
        extra["photo_credit"] = ('' if not OFF_PHOTOS else
            ' Some product photos come from <a href="https://world.openfoodfacts.org/" target="_blank" rel="noopener">Open Food Facts</a> (ODbL database, CC BY-SA photos).' if lang == "en" else
            ' Certaines photos de produits proviennent d\'<a href="https://fr.openfoodfacts.org/" target="_blank" rel="noopener">Open Food Facts</a> (base ODbL, photos CC BY-SA).')
        extra["brand_mark"] = mark
        extra["icons"] = icons
        render_index(site, snapshot, week, df.height, extra, lang)
    write_sitemap(site, snapshot)
    check_no_upstream_refs(ROOT / "web")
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
