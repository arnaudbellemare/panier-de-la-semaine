# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0", "requests>=2.32", "pillow>=10"]
# ///
"""
Real product photos for the deals.

1. Retailer sitemaps (published for crawlers; honest user agent) give product name + UPC barcode:
   metro.ca / superc.ca list ~25k products as .../<name-slug>/p/<UPC>.
2. Each deal is matched to sitemap products by name and format; the top candidates' barcodes are
   looked up on Open Food Facts (open database, ODbL; photos CC BY-SA), and a candidate is accepted only
   if OFF's brand and quantity agree with the flyer line.
3. The accepted front photo is downloaded (full size) into data/images_off/<upc>.jpg and recorded in
   data/image_matches.json, keyed by the flyer's image name (stable for a product across weeks), so a
   product is resolved once. web.py prefers these photos over the super-resolved thumbnails.

    uv run --script images.py               # match + resolve the latest snapshot (network: sitemaps weekly, OFF per UPC)
    uv run --script images.py --report      # show match statistics only
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import requests

ROOT = Path(__file__).resolve().parent
SITEMAPS = {"metro": "https://www.metro.ca/sitemap-ecomm-fr-qc.xml", "superc": "https://www.superc.ca/sitemap-ecomm-fr.xml"}
SM_DIR = ROOT / "data" / "sitemaps"
OFF_DIR = ROOT / "data" / "off"           # cached OFF product records (hits and misses)
IMG_DIR = ROOT / "data" / "images_off"    # downloaded photos by UPC
INDEX = ROOT / "data" / "upc_index.json"
MATCHES = ROOT / "data" / "image_matches.json"
UA = {"User-Agent": "PanierDeLaSemaine/1.0 (+https://panier.gestionvelora.com; info@gestionvelora.com)"}
OFF_MIN_INTERVAL = 0.7  # seconds between OFF product requests (their guideline: ≤ 100/min)
SEARCH_MIN_INTERVAL = 1.5  # seconds between search calls
log = logging.getLogger("images")

STOP = set("de du des la le les et a au aux en l d un une pour avec sans par sur ou the and of with un une".split())
GENERIC = {"frais", "fraiche", "fraiches", "surgele", "surgeles", "surgelee", "format", "econo", "club", "assortis", "assorties", "varietes", "saveurs"}


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", unicodedata.normalize("NFD", s or "").encode("ascii", "ignore").decode().lower())


def toks(s: str | None) -> set[str]:
    return {w for w in norm(s).split() if w not in STOP and len(w) > 1}


def nums(s: str | None) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", s or "")}


# ---------------------------------------------------------------- 1. sitemap → UPC index
def refresh_sitemaps(max_age_days: int = 7) -> None:
    SM_DIR.mkdir(parents=True, exist_ok=True)
    for key, url in SITEMAPS.items():
        f = SM_DIR / f"{key}.xml"
        if f.exists() and datetime.now() - datetime.fromtimestamp(f.stat().st_mtime) < timedelta(days=max_age_days):
            continue
        try:
            r = requests.get(url, headers=UA, timeout=120); r.raise_for_status(); f.write_bytes(r.content)
            log.info("sitemap %s: %s bytes", key, f"{len(r.content):,}")
        except requests.RequestException as e:
            log.warning("sitemap %s unavailable (%s); using cached copy if any", key, e)


def build_index() -> dict[str, dict]:
    index: dict[str, dict] = {}
    for f in sorted(SM_DIR.glob("*.xml")):
        for m in re.finditer(r"<loc>https://[^<]+/([^/<]+)/p/(\d{8,14})</loc>", f.read_text(encoding="utf-8", errors="replace")):
            slug, upc = m.group(1).replace("-", " "), m.group(2)
            e = index.setdefault(upc, {"slug": slug, "src": []})
            if f.stem not in e["src"]: e["src"].append(f.stem)
    INDEX.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    log.info("UPC index: %d products from %s", len(index), [f.stem for f in SM_DIR.glob('*.xml')])
    return index


# ---------------------------------------------------------------- 2. deal → candidate UPCs
def candidates(index: dict, inv: dict, desc: str, brand: str, fmt: str, k: int = 6) -> list[tuple[str, float]]:
    q = toks(desc) | toks(brand)
    q_sig = q - GENERIC
    if not q_sig:
        return []
    scores: dict[str, float] = defaultdict(float)
    for t in q_sig:
        for upc in inv.get(t, ()):
            scores[upc] += 1.0
    out = []
    fq = nums(fmt)
    for upc, n in scores.items():
        st = index[upc]["t"]
        score = n / len(q_sig) * 0.6 + n / max(len(st - GENERIC), 1) * 0.4
        fs = nums(index[upc]["slug"])
        if fq and fs and not (fq & fs): score -= 0.25
        dq, ds = toks(desc), st
        if ("surgele" in ds or "surgelee" in ds or "surgeles" in ds) != ("surgele" in dq or "surgelee" in dq or "surgeles" in dq): score -= 0.2
        out.append((upc, round(score, 3)))
    return sorted(out, key=lambda x: -x[1])[:k]


# ---------------------------------------------------------------- 3. Open Food Facts verification + photo
_last = [0.0]
def off_product(upc: str) -> dict | None:
    OFF_DIR.mkdir(parents=True, exist_ok=True)
    f = OFF_DIR / f"{upc}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8")) or None
    wait = OFF_MIN_INTERVAL - (time.time() - _last[0])
    if wait > 0: time.sleep(wait)
    _last[0] = time.time()
    try:
        r = requests.get(f"https://world.openfoodfacts.org/api/v2/product/{upc}.json",
                         params={"fields": "product_name,product_name_fr,brands,quantity,image_front_url,image_url"}, headers=UA, timeout=30)
        j = r.json() if r.ok else {}
    except (requests.RequestException, ValueError):
        return None  # transient: don't cache
    p = j.get("product") if j.get("status") == 1 else None
    f.write_text(json.dumps(p or {}, ensure_ascii=False), encoding="utf-8")
    return p


def brand_ok(deal_brand: str, off_brands) -> bool:
    if deal_brand in ("", "---", None):
        return True
    if isinstance(off_brands, list): off_brands = ", ".join(off_brands)
    a, b = toks(deal_brand), toks(off_brands)
    return bool(a & b) or norm(deal_brand).replace(" ", "") in norm(off_brands).replace(" ", "")


def quantity_ok(fmt: str, off_qty: str) -> bool:
    fq, oq = nums(fmt), nums(off_qty)
    return not fq or not oq or bool(fq & oq)


def name_ok(desc: str, off_name: str) -> bool:
    a, b = toks(desc) - GENERIC, toks(off_name)
    return not a or bool(a & b)


def full_image_url(u: str) -> str:
    return re.sub(r"\.(\d+)\.jpg$", ".full.jpg", u)


def download(url: str, upc: str) -> Path | None:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    f = IMG_DIR / f"{upc}.jpg"
    if f.exists():
        return f
    try:
        r = requests.get(url, headers=UA, timeout=60)
        if r.ok and r.content:
            f.write_bytes(r.content); return f
    except requests.RequestException:
        pass
    return None


def brand_tag(brand: str) -> str:
    t = unicodedata.normalize("NFD", brand).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def off_brand_products(brand: str) -> list[dict]:
    """All Open Food Facts products of a brand that have a photo (search-a-licious service), cached per brand tag.
    Failures are never cached so a throttled call is retried next run."""
    OFF_DIR.mkdir(parents=True, exist_ok=True)
    tag = brand_tag(brand)
    f = OFF_DIR / f"brand_{tag}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    out: list[dict] = []
    for page in (1, 2, 3):
        wait = SEARCH_MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()
        try:
            r = requests.get("https://search.openfoodfacts.org/search", headers=UA, timeout=40,
                             params={"q": f'brands:"{tag}"', "fields": "code,product_name,product_name_fr,brands,quantity,image_front_url", "page_size": 100, "page": page})
            if r.status_code != 200:
                log.warning("OFF search %s: HTTP %s", tag, r.status_code); return out
            j = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("OFF search %s: %s", tag, e); return out
        hits = j.get("hits", []); out += [h for h in hits if h.get("image_front_url")]
        if len(hits) < 100 or page * 100 >= int(j.get("count") or 0): break
    f.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


# small FR→EN bridge: OFF names for Canadian products are often English
FR_EN = {"jus": "juice", "orange": "orange", "pomme": "apple", "lait": "milk", "beurre": "butter", "fromage": "cheese", "yogourt": "yogurt", "yogourts": "yogurt",
         "poulet": "chicken", "boeuf": "beef", "porc": "pork", "dinde": "turkey", "dindon": "turkey", "jambon": "ham", "saucisses": "sausages", "saucisse": "sausage",
         "biscuits": "cookies", "craquelins": "crackers", "croustilles": "chips", "cereales": "cereal", "gruau": "oatmeal", "pain": "bread", "pains": "bread",
         "soupe": "soup", "sauce": "sauce", "pates": "pasta", "riz": "rice", "huile": "oil", "olive": "olive", "sucre": "sugar", "farine": "flour", "oeufs": "eggs",
         "boisson": "drink", "gazeuse": "soda", "eau": "water", "cafe": "coffee", "the": "tea", "chocolat": "chocolate", "creme": "cream", "glacee": "ice",
         "surgele": "frozen", "surgeles": "frozen", "surgelee": "frozen", "legumes": "vegetables", "fruits": "fruits", "tomates": "tomatoes", "thon": "tuna",
         "saumon": "salmon", "crevettes": "shrimp", "mayonnaise": "mayonnaise", "ketchup": "ketchup", "moutarde": "mustard", "vinaigrette": "dressing",
         "tartinade": "spread", "confiture": "jam", "arachide": "peanut", "arachides": "peanut", "amandes": "almond", "noix": "nuts", "barres": "bars", "barre": "bar",
         "shampooing": "shampoo", "revitalisant": "conditioner", "dentifrice": "toothpaste", "savon": "soap", "couches": "diapers", "detergent": "detergent",
         "lessive": "laundry", "papier": "paper", "hygienique": "toilet", "essuie": "towels", "mouchoirs": "tissues", "collations": "snacks", "pizza": "pizza"}


def score_product(desc: str, fmt: str, p: dict) -> float:
    q = toks(desc) - GENERIC
    q_en = {FR_EN.get(t, t) for t in q}
    names = toks(p.get("product_name_fr", "")) | toks(p.get("product_name", ""))
    overlap = len((q | q_en) & names) / max(len(q), 1)
    fq, oq = nums(fmt), nums(p.get("quantity", ""))
    qty = 0.0 if not fq or not oq else (0.45 if fq & oq else -0.35)
    return round(min(overlap, 1.0) * 0.6 + qty, 3)


def resolve(index: dict, deals: pl.DataFrame, matches: dict, budget: int | None) -> dict:
    """Branded deals: pick the best of the brand's Open Food Facts products by name + quantity; download its photo."""
    todo = deals.filter(pl.col("image_url").is_not_null() & (pl.col("brand") != "---")).unique(subset=["image_url"])
    done = brands_seen = 0
    seen_brands: set[str] = set()
    for r in todo.iter_rows(named=True):
        stem = Path(r["image_url"].rsplit("/", 1)[-1]).stem
        if stem in matches:
            continue
        brand = r["brand"]
        if brand_tag(brand) not in seen_brands:
            if budget is not None and brands_seen >= budget:
                break
            seen_brands.add(brand_tag(brand)); brands_seen += 1
        prods = off_brand_products(brand)
        rec = {"desc": r["description"], "brand": brand, "fmt": r["format"], "store": r["store"], "checked": date.today().isoformat(), "upc": None}
        ranked = sorted(((score_product(r["description"], r["format"], p), p) for p in prods), key=lambda x: -x[0])
        if ranked and ranked[0][0] >= 0.5:
            score, p = ranked[0]
            img = download(full_image_url(p["image_front_url"]), p["code"])
            if img:
                rec.update(upc=p["code"], score=score, off_name=p.get("product_name_fr") or p.get("product_name", ""), off_brand=", ".join(p["brands"]) if isinstance(p.get("brands"), list) else p.get("brands", ""),
                           off_qty=p.get("quantity", ""), file=img.name, source="openfoodfacts")
                done += 1
        matches[stem] = rec
        if done and done % 40 == 0:
            MATCHES.write_text(json.dumps(matches, ensure_ascii=False, indent=0), encoding="utf-8")
    MATCHES.write_text(json.dumps(matches, ensure_ascii=False, indent=0), encoding="utf-8")
    log.info("resolved %d new photos across %d brands; total matched products: %d", done, brands_seen, sum(1 for m in matches.values() if m.get("upc")))
    return matches


def latest_deals() -> pl.DataFrame:
    parts = sorted((ROOT / "data" / "deals").glob("snapshot_date=*"))
    return pl.read_parquet(str(parts[-1] / "deals.parquet"))


def report(matches: dict, deals: pl.DataFrame) -> None:
    stems = [Path(u.rsplit("/", 1)[-1]).stem for u in deals["image_url"].to_list() if u]
    hit = sum(1 for s in stems if matches.get(s, {}).get("upc"))
    print(f"deals: {len(stems)} | with a real photo: {hit} ({hit / max(len(stems), 1):.0%})")
    by_cat = defaultdict(lambda: [0, 0])
    for s, c in zip(stems, deals["category"].to_list()):
        by_cat[c][1] += 1; by_cat[c][0] += bool(matches.get(s, {}).get("upc"))
    for c, (h, n) in sorted(by_cat.items(), key=lambda x: -x[1][1]):
        print(f"  {c:38s} {h:4d}/{n:<4d} {h / n:.0%}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", action="store_true"); ap.add_argument("--budget", type=int, help="max brands to query this run")
    ap.add_argument("--no-sitemaps", action="store_true", help="don't refresh sitemaps")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    matches = json.loads(MATCHES.read_text(encoding="utf-8")) if MATCHES.exists() else {}
    deals = latest_deals()
    if a.report:
        report(matches, deals); return 0
    if not a.no_sitemaps:
        refresh_sitemaps()
    index = build_index() if not INDEX.exists() or not a.no_sitemaps else json.loads(INDEX.read_text(encoding="utf-8"))
    resolve(index, deals, matches, a.budget)
    report(matches, deals)
    return 0


if __name__ == "__main__":
    sys.exit(main())
