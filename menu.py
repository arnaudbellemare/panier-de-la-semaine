# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0"]
# ///
"""
Build the AI-ready digest of this week's grocery deals.

Reads household.toml, refreshes the snapshot if it's stale (runs scrape.py),
keeps only food categories for the stores you shop at, normalises prices,
and prints compact markdown the meal-planning skill consumes.

    uv run --script menu.py                     # today's digest, household defaults
    uv run --script menu.py --budget 90         # override budget
    uv run --script menu.py --store IGA --store METRO
    uv run --script menu.py --all-stores
    uv run --script menu.py --refresh           # force a re-scrape first
    uv run --script menu.py --no-refresh        # never scrape, even if stale
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parent
DATA_GLOB = str(ROOT / "data" / "deals" / "**" / "*.parquet")
HOUSEHOLD = ROOT / "household.toml"

NON_FOOD = {
    "Soins du corps - Beauté", "Produits ménagers", "Produits pour les animaux",
    "Produits pour les bébés", "Contenants - Outils - Papiers", "Divers",
}
ALCOHOL = {"Bières - Vins"}

# Ingredient-first ordering so proteins and produce come before snacks.
CATEGORY_ORDER = [
    "Viandes", "Volailles", "Fruits de mer - Poissons", "Charcuterie",
    "Fruits - Légumes - Noix", "Produits laitiers - Glaces", "Pâtes - Farines - Oeufs",
    "Céréales - Gruau - Riz", "Boulangerie - Pâtisserie", "Conserves - Prêt-à-manger - Soupes",
    "Condiments - Huiles - Sauces", "Confitures - Tartinades - Sirops", "Aliments surgelés",
    "Biologique - Naturel", "Café - Thés - Tisanes", "Boissons - Eau - Jus",
    "Biscuits - Collations - Friandises", "Bières - Vins",
]

RE_FORMAT = re.compile(r"^(\d+(?:[.,]\d+)?)(?:\s*-\s*(\d+(?:[.,]\d+)?))?\s*(kg|g|ml|l)\b", re.I)


def load_household() -> dict:
    with HOUSEHOLD.open("rb") as f:
        return tomllib.load(f)


def latest_snapshot() -> date | None:
    parts = sorted(p.name.split("=", 1)[1] for p in (ROOT / "data" / "deals").glob("snapshot_date=*"))
    return date.fromisoformat(parts[-1]) if parts else None


def refresh() -> None:
    uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
    print("refreshing deals from supermarches.ca …", file=sys.stderr)
    subprocess.run([uv, "run", "--script", str(ROOT / "scrape.py")], check=True, cwd=ROOT)


def per_100_value(unit_price: float | None, unit: str | None, fmt: str | None,
                  price_per_kg: float | None) -> tuple[float, str] | None:
    """(price per 100 g or 100 ml, "g"|"ml") when the format tells us the size."""
    if unit in ("lb", "kg") and price_per_kg:
        return round(price_per_kg / 10, 2), "g"
    if unit_price is None or not fmt:
        return None
    m = RE_FORMAT.match(fmt.strip())
    if not m:
        return None
    lo = float(m.group(1).replace(",", "."))
    hi = float(m.group(2).replace(",", ".")) if m.group(2) else lo
    size, u = (lo + hi) / 2, m.group(3).lower()
    if u in ("kg", "l"):
        size *= 1000
    if size <= 0:
        return None
    return round(unit_price / size * 100, 2), ("ml" if u in ("ml", "l") else "g")


def per_100(unit_price, unit, fmt, price_per_kg) -> str | None:
    v = per_100_value(unit_price, unit, fmt, price_per_kg)
    return f"{v[0]:.2f}/100{v[1]}" if v else None


def load_deals(snapshot: date) -> pl.DataFrame:
    df = pl.read_parquet(DATA_GLOB, hive_partitioning=True)
    if df["snapshot_date"].dtype != pl.Date:
        df = df.with_columns(pl.col("snapshot_date").cast(pl.Utf8).str.to_date())
    return df.filter(pl.col("snapshot_date") == snapshot).unique(subset=["deal_id"], keep="first")


def flyer_week(df: pl.DataFrame) -> tuple[date | None, date | None]:
    # The dominant (start, end) pair is the flyer week; outliers are multi-week promos.
    top = (df.drop_nulls(["start_date", "end_date"])
             .group_by("start_date", "end_date").len()
             .sort("len", descending=True))
    return (top[0, "start_date"], top[0, "end_date"]) if top.height else (None, None)


def build_digest(df: pl.DataFrame, hh: dict, budget: float, stores: list[str] | None,
                 max_per_cat: int, snapshot: date) -> str:
    total = df.height
    if stores:
        df = df.filter(pl.col("store").str.to_uppercase().is_in([s.upper() for s in stores]))
    excluded = set(NON_FOOD)
    if not hh.get("include_alcohol", False):
        excluded |= ALCOHOL
    df = df.filter(~pl.col("category").is_in(list(excluded)))
    avoid = [a for a in hh.get("avoid", []) if a.strip()]
    if avoid:
        pat = "(?i)" + "|".join(re.escape(a) for a in avoid)
        df = df.filter(~(pl.col("description").str.contains(pat) | pl.col("brand").str.contains(pat)))

    start, end = flyer_week(df)
    week = f"{start} → {end}" if start else "dates unknown"
    lines = [
        f"# Spéciaux — flyer week {week}",
        f"Snapshot {snapshot} · Stores: {', '.join(stores) if stores else 'ALL'} · "
        f"Budget: {budget:.0f} $ · People: {hh.get('people', '?')} · Meals: {hh.get('meals', '7 dinners')}",
        f"Diet: {hh.get('diet') or '—'} · Avoid: {', '.join(avoid) or '—'} · "
        f"Likes: {', '.join(hh.get('likes', [])) or '—'}",
        f"Staples on hand (never buy, never cost): {', '.join(hh.get('staples', []))}",
        f"configured = {str(hh.get('configured', False)).lower()}",
        "",
        f"{df.height} food deals shown (of {total} in snapshot). Flyer prices only — anything not "
        f"listed below is regular price and must be estimated and flagged.",
        "",
    ]

    order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    cats = sorted(df["category"].unique().to_list(), key=lambda c: order.get(c, 99))
    for cat in cats:
        grp = df.filter(pl.col("category") == cat).sort("unit_price", nulls_last=True)
        lines.append(f"## {cat} ({grp.height})")
        for r in grp.head(max_per_cat).iter_rows(named=True):
            name = r["description"]
            if r["brand"] and r["brand"] != "---":
                name += f" · {r['brand']}"
            fmt = f" {r['format']}" if r["format"] and r["format"] != "---" else ""
            p100 = per_100(r["unit_price"], r["unit"], r["format"], r["price_per_kg"])
            p100 = f" ({p100})" if p100 else ""
            note = r["note"] or ""
            if r["brand"] and note.startswith(r["brand"]):  # sub-line usually repeats the brand
                note = note[len(r["brand"]):].lstrip(" |")
            note = f" — {note}" if note and "Voir variétés" not in note else ""
            lines.append(f"- {name}{fmt} — {r['price_raw']}{p100} @ {r['store']}{note}")
        if grp.height > max_per_cat:
            lines.append(f"- … +{grp.height - max_per_cat} more (cheapest {max_per_cat} shown)")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--budget", type=float)
    ap.add_argument("--store", action="append")
    ap.add_argument("--all-stores", action="store_true")
    ap.add_argument("--max-per-cat", type=int, default=45)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--refresh", action="store_true", help="re-scrape before building")
    g.add_argument("--no-refresh", action="store_true", help="never scrape, even if stale")
    a = ap.parse_args()

    hh = load_household()
    snap = latest_snapshot()
    if a.refresh or (snap != date.today() and not a.no_refresh):
        refresh()
        snap = latest_snapshot()
    if snap is None:
        print("no snapshot available; run scrape.py", file=sys.stderr)
        return 1

    stores = None if a.all_stores else (a.store or hh.get("stores") or None)
    budget = a.budget if a.budget is not None else float(hh.get("budget", 100))
    print(build_digest(load_deals(snap), hh, budget, stores, a.max_per_cat, snap))
    return 0


if __name__ == "__main__":
    sys.exit(main())
