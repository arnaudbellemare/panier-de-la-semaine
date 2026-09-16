# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "requests>=2.32",
#   "selectolax>=0.3.21",
#   "polars>=1.0",
# ]
# ///
"""
Scrape every active grocery deal on supermarches.ca and store a daily
Parquet snapshot under data/deals/snapshot_date=YYYY-MM-DD/deals.parquet.

The site has no sitemap or API. The listing endpoint
    /pages/default.asp?page=N&pagesize=100&cid=<category id>
is the only reliable enumeration surface (pagesize caps at 100 server-side).
We walk every category from the sidebar of /epicerie.asp so each deal row
carries its category; the same deal can legitimately appear under several
categories, so the natural key of a row is (deal_id, category_id).

Usage:
    uv run --script scrape.py            # scrape today
    uv run --script scrape.py --dry-run  # parse but don't write
"""
from __future__ import annotations

import argparse
import html
import logging
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import polars as pl
import requests
from selectolax.parser import HTMLParser, Node

BASE = "https://supermarches.ca/"
LISTING = urljoin(BASE, "pages/default.asp")
PAGESIZE = 100  # server silently clamps anything larger to 100
REQUEST_DELAY_S = 1.0  # be polite: small ASP site behind Cloudflare
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0 Safari/537.36"
)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "deals"
REPORTS_DIR = ROOT / "reports"

log = logging.getLogger("scrape")

# French + English month abbreviations as the site prints them ("10 Sep 26").
MONTHS = {
    "jan": 1, "janv": 1,
    "fev": 2, "fév": 2, "feb": 2, "févr": 2,
    "mar": 3, "mars": 3,
    "avr": 4, "apr": 4,
    "mai": 5, "may": 5,
    "jun": 6, "juin": 6,
    "jul": 7, "juil": 7,
    "aou": 8, "aoû": 8, "août": 8, "aug": 8,
    "sep": 9, "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12, "déc": 12,
}

NUM = r"(\d+(?:[.,]\d+)?)"
DEC = r"(\d+[.,]\d{2})"  # a price with cents; distinguishes "2 / 4.00" from "4.00 / ch."
RE_MULTI = re.compile(rf"^(\d+)\s*/\s*{DEC}(?:\s*ou\s*{NUM}\s*/\s*ch\.?)?$", re.I)
RE_LB_KG = re.compile(rf"^{NUM}\s*/\s*lb\.?(?:\s*{NUM}\s*/\s*kg\.?)?$", re.I)
RE_UNIT = re.compile(rf"^{NUM}\s*/\s*([\w'éèêàû.-]+?)\.?$", re.I)
RE_DATE = re.compile(r"(\d{1,2})\s*([A-Za-zéûô]+)\.?\s*(\d{2,4})")
RE_DEAL_ID = re.compile(r"displaycart\.asp\?id=(\d+)")
RE_PAGER = re.compile(r"Page\s*(\d+)\s*sur\s*(?:&nbsp;|\s)*(\d+)")
RE_CAT_LINK = re.compile(r"pages/default\.asp\?(?:[^\"']*&)?t=([^&\"']+)&cid=(\d+)")


def _num(s: str | None) -> float | None:
    return float(s.replace(",", ".")) if s else None


def parse_price(raw: str) -> dict:
    """Turn the site's price cell into structured fields.

    Observed shapes:
        "8.99 / ch."                 unit price, each
        "2 / 4.00"                   multi-buy
        "3 / 10.00 ou 4.99 / ch."    multi-buy with single-unit alternative
        "12.99 / lb 28.64 / kg"      weight, with kg equivalent
        "28.99 / caisse", "17.64 / pqt", "6.00 / sac"
    Anything else is left unparsed (price None) but price_raw is always kept.
    """
    out = {
        "price": None, "qty": None, "unit": None, "unit_price": None,
        "price_per_kg": None, "alt_single_price": None,
    }
    s = " ".join(raw.split())
    if not s:
        return out

    if m := RE_MULTI.match(s):
        qty, price, alt = int(m.group(1)), _num(m.group(2)), _num(m.group(3))
        out.update(price=price, qty=qty, unit="ch",
                   unit_price=round(price / qty, 2), alt_single_price=alt)
        return out

    if m := RE_LB_KG.match(s):
        price = _num(m.group(1))
        out.update(price=price, qty=1, unit="lb", unit_price=price,
                   price_per_kg=_num(m.group(2)))
        return out

    if m := RE_UNIT.match(s):
        price, unit = _num(m.group(1)), m.group(2).lower().rstrip(".")
        out.update(price=price, qty=1, unit=unit, unit_price=price)
        if unit == "kg":
            out["price_per_kg"] = price
        return out

    log.warning("unparsed price cell: %r", raw)
    return out


def parse_dates(cell: str) -> tuple[date | None, date | None]:
    found = []
    for d, mon, y in RE_DATE.findall(cell.replace("\xa0", " ")):
        mnum = MONTHS.get(mon.lower().rstrip("."))
        if not mnum:
            log.warning("unknown month token %r in %r", mon, cell)
            found.append(None)
            continue
        year = int(y) + (2000 if len(y) == 2 else 0)
        try:
            found.append(date(year, mnum, int(d)))
        except ValueError:
            found.append(None)
    found += [None, None]
    return found[0], found[1]


def _text(node: Node | None) -> str:
    if node is None:
        return ""
    return html.unescape(" ".join(node.text(separator=" ").split())).replace("\xa0", " ").strip()


def _split_br(node: Node | None) -> tuple[str, str]:
    """Description cell is 'Main line<br>secondary note'. Return both halves."""
    if node is None:
        return "", ""
    parts = re.split(r"<br\s*/?>", node.html, flags=re.I)
    clean = [html.unescape(" ".join(re.sub(r"<[^>]+>", " ", p).split())).replace("\xa0", " ") for p in parts]
    clean = [c for c in clean if c]
    return (clean[0] if clean else ""), (" | ".join(clean[1:]) if len(clean) > 1 else "")


def parse_rows(page_html: str, category: str, category_id: int) -> list[dict]:
    tree = HTMLParser(page_html)
    rows = []
    for tr in tree.css("tr[onmouseover]"):
        tds = tr.css("td")
        if len(tds) < 7:
            continue
        m = RE_DEAL_ID.search(tds[0].html) or RE_DEAL_ID.search(tds[1].html)
        if not m:
            continue
        img = tds[0].css_first("img") or tds[0].css_first("image")
        img_src = img.attributes.get("src", "") if img else ""
        desc, note = _split_br(tds[1].css_first("a") or tds[1])
        start, end = parse_dates(_text(tds[5]))
        store_cell = tds[6]
        store = _text(store_cell).split(" Circ.")[0].strip()
        flyer = store_cell.css_first('a[title="Circulaire"]')
        price_raw = _text(tds[4])
        rows.append({
            "deal_id": int(m.group(1)),
            "description": desc,
            "note": note,
            "format": _text(tds[2]),
            "brand": _text(tds[3]),
            "price_raw": price_raw,
            **parse_price(price_raw),
            "start_date": start,
            "end_date": end,
            "store": store,
            "category": category,
            "category_id": category_id,
            "image_url": urljoin(BASE, img_src) if img_src else None,
            "flyer_url": flyer.attributes.get("href") if flyer else None,
        })
    return rows


def parse_pager(page_html: str) -> tuple[int, int]:
    m = RE_PAGER.search(page_html)
    return (int(m.group(1)), int(m.group(2))) if m else (1, 1)


def discover_categories(session: requests.Session) -> list[tuple[int, str]]:
    r = session.get(urljoin(BASE, "epicerie.asp"), timeout=30)
    r.raise_for_status()
    r.encoding = "utf-8"  # server omits charset in Content-Type; body is UTF-8
    seen: dict[int, str] = {}
    for name, cid in RE_CAT_LINK.findall(r.text):
        cid = int(cid)
        name = html.unescape(name).strip()
        seen.setdefault(cid, name)
    if not seen:
        raise RuntimeError("no category links found on epicerie.asp — page layout changed?")
    return sorted(seen.items())


def scrape_category(session: requests.Session, cid: int, name: str) -> list[dict]:
    rows: list[dict] = []
    page = 1
    while True:
        r = session.get(LISTING, params={"page": page, "pagesize": PAGESIZE, "cid": cid, "t": name}, timeout=30)
        r.raise_for_status()
        r.encoding = "utf-8"
        batch = parse_rows(r.text, name, cid)
        cur, total = parse_pager(r.text)
        rows.extend(batch)
        log.info("  %-40s page %d/%d  +%d rows", name, cur, total, len(batch))
        if not batch or cur >= total:
            break
        page += 1
        time.sleep(REQUEST_DELAY_S)
    return rows


def build_frame(rows: list[dict], snapshot: date) -> pl.DataFrame:
    scraped_at = datetime.now(timezone.utc)
    df = pl.DataFrame(rows, schema={
        "deal_id": pl.Int64,
        "description": pl.Utf8,
        "note": pl.Utf8,
        "format": pl.Utf8,
        "brand": pl.Utf8,
        "price_raw": pl.Utf8,
        "price": pl.Float64,
        "qty": pl.Int64,
        "unit": pl.Utf8,
        "unit_price": pl.Float64,
        "price_per_kg": pl.Float64,
        "alt_single_price": pl.Float64,
        "start_date": pl.Date,
        "end_date": pl.Date,
        "store": pl.Utf8,
        "category": pl.Utf8,
        "category_id": pl.Int64,
        "image_url": pl.Utf8,
        "flyer_url": pl.Utf8,
    })
    return (
        df.unique(subset=["deal_id", "category_id"], keep="first")
          .with_columns(
              pl.lit(snapshot).alias("snapshot_date"),
              pl.lit(scraped_at).alias("scraped_at"),
          )
          .sort(["store", "category", "unit_price"], nulls_last=True)
    )


def write_snapshot(df: pl.DataFrame, snapshot: date) -> Path:
    part = DATA_DIR / f"snapshot_date={snapshot.isoformat()}"
    part.mkdir(parents=True, exist_ok=True)
    out = part / "deals.parquet"
    # Hive layout: the partition column lives in the directory name, not the file.
    df.drop("snapshot_date").write_parquet(out, compression="zstd")
    return out


def write_reports(df: pl.DataFrame, snapshot: date) -> None:
    """A human-readable 'list of sales' regenerated on every run."""
    REPORTS_DIR.mkdir(exist_ok=True)
    listing = (
        df.unique(subset=["deal_id"], keep="first")
          .select("store", "category", "description", "brand", "format",
                  "price_raw", "unit_price", "start_date", "end_date")
          .sort(["store", "category", "unit_price"], nulls_last=True)
    )
    listing.write_csv(REPORTS_DIR / "latest.csv")
    lines = [f"# Spéciaux supermarches.ca — {snapshot.isoformat()}", "",
             f"{listing.height} deals across {df['store'].n_unique()} stores.", ""]
    for (store,), grp in listing.group_by("store", maintain_order=True):
        lines += [f"## {store}  ({grp.height})", "",
                  "| Catégorie | Produit | Marque | Format | Prix | Fin |", "|---|---|---|---|---|---|"]
        for r in grp.iter_rows(named=True):
            lines.append(f"| {r['category']} | {r['description']} | {r['brand']} | {r['format']} "
                         f"| {r['price_raw']} | {r['end_date'] or ''} |")
        lines.append("")
    (REPORTS_DIR / "latest.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="scrape and parse but write nothing")
    ap.add_argument("--date", type=date.fromisoformat, default=date.today(),
                    help="snapshot date to label this run (default: today)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)

    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.5"})

    t0 = time.time()
    cats = discover_categories(session)
    log.info("discovered %d categories", len(cats))

    rows: list[dict] = []
    for cid, name in cats:
        rows.extend(scrape_category(session, cid, name))
        time.sleep(REQUEST_DELAY_S)

    df = build_frame(rows, args.date)
    unparsed = df.filter(pl.col("price").is_null()).height
    log.info("%d rows (%d unique deals, %d stores, %d categories) in %.0fs; %d unparsed prices",
             df.height, df["deal_id"].n_unique(), df["store"].n_unique(),
             df["category"].n_unique(), time.time() - t0, unparsed)

    if df.height == 0:
        log.error("scraped zero rows — refusing to write an empty snapshot")
        return 2
    if args.dry_run:
        print(df.head(20))
        return 0

    out = write_snapshot(df, args.date)
    write_reports(df, args.date)
    log.info("wrote %s (%d bytes) and reports/latest.{md,csv}", out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
