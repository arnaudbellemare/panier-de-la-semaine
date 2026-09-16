# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "duckdb>=1.0",
#   "polars>=1.0",
# ]
# ///
"""
Query the Parquet snapshots written by scrape.py and print a list of sales.

Examples:
    uv run --script query.py                          # everything in the latest snapshot
    uv run --script query.py --store MAXI --store "SUPER C"
    uv run --script query.py --cat Viandes --sort price
    uv run --script query.py --search poulet --max 6
    uv run --script query.py --unit lb                # weight-priced items only
    uv run --script query.py --new                    # deals that were not in the previous snapshot
    uv run --script query.py --ending 1               # deals ending within 1 day
    uv run --script query.py --date 2026-09-10        # a past snapshot
    uv run --script query.py --format csv > liste.csv
    uv run --script query.py --format md  > liste.md
    uv run --script query.py --sql "SELECT store, count(*) n FROM deals GROUP BY 1 ORDER BY 2 DESC"
    uv run --script query.py --stores                 # list stores / categories / snapshot dates
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import duckdb
import polars as pl

ROOT = Path(__file__).resolve().parent
GLOB = str(ROOT / "data" / "deals" / "*" / "*.parquet")

DISPLAY_COLS = ["store", "category", "description", "brand", "format",
                "price_raw", "unit_price", "end_date"]


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"""
        CREATE VIEW deals AS
        SELECT * FROM read_parquet('{GLOB}', hive_partitioning = true)
    """)
    return con


def snapshot_dates(con) -> list[date]:
    return [r[0] for r in con.execute(
        "SELECT DISTINCT snapshot_date FROM deals ORDER BY 1").fetchall()]


def build_query(a: argparse.Namespace, snap: date, prev: date | None) -> tuple[str, list]:
    where = ["snapshot_date = ?"]
    params: list = [snap]

    if a.store:
        where.append("upper(store) IN (" + ",".join("?" * len(a.store)) + ")")
        params += [s.upper() for s in a.store]
    if a.cat:
        where.append("(" + " OR ".join(["category ILIKE ?"] * len(a.cat)) + ")")
        params += [f"%{c}%" for c in a.cat]
    if a.search:
        where.append("(description ILIKE ? OR brand ILIKE ? OR note ILIKE ?)")
        params += [f"%{a.search}%"] * 3
    if a.max is not None:
        where.append("unit_price <= ?")
        params.append(a.max)
    if a.unit:
        where.append("unit = ?")
        params.append(a.unit.lower())
    if a.ending is not None:
        where.append("end_date <= ?")
        params.append(date.fromordinal(snap.toordinal() + a.ending))
    if a.new:
        if prev is None:
            print("--new needs at least two snapshots; only one exists.", file=sys.stderr)
            sys.exit(1)
        where.append("deal_id NOT IN (SELECT deal_id FROM deals WHERE snapshot_date = ?)")
        params.append(prev)

    order = {
        "price": "unit_price NULLS LAST, store",
        "store": "store, category, unit_price NULLS LAST",
        "end": "end_date, store, unit_price NULLS LAST",
        "name": "description, store",
    }[a.sort]

    sql = f"""
        SELECT {', '.join(DISPLAY_COLS)}
        FROM deals
        WHERE {' AND '.join(where)}
        QUALIFY row_number() OVER (PARTITION BY deal_id ORDER BY category) = 1
        ORDER BY {order}
    """
    if a.limit:
        sql += f" LIMIT {int(a.limit)}"
    return sql, params


def to_frame(cur: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    """DuckDB -> polars without the pyarrow bridge."""
    cols = [d[0] for d in cur.description]
    return pl.DataFrame(cur.fetchall(), schema=cols, orient="row")


def emit(df: pl.DataFrame, fmt: str) -> None:
    if fmt == "csv":
        sys.stdout.write(df.write_csv())
    elif fmt == "md":
        cols = df.columns
        print("| " + " | ".join(cols) + " |")
        print("|" + "---|" * len(cols))
        for row in df.iter_rows():
            print("| " + " | ".join("" if v is None else str(v) for v in row) + " |")
    else:
        with pl.Config(tbl_rows=-1, tbl_cols=-1, fmt_str_lengths=60, tbl_width_chars=200,
                       tbl_hide_column_data_types=True, tbl_hide_dataframe_shape=True):
            print(df, flush=True)
        print(f"\n{df.height} deals", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", action="append", help="store name (repeatable)")
    ap.add_argument("--cat", action="append", help="category substring (repeatable)")
    ap.add_argument("--search", help="substring in description / brand / note")
    ap.add_argument("--max", type=float, help="max unit price")
    ap.add_argument("--unit", help="ch, lb, kg, caisse, pqt, sac")
    ap.add_argument("--ending", type=int, metavar="DAYS", help="ends within N days of the snapshot")
    ap.add_argument("--new", action="store_true", help="only deals absent from the previous snapshot")
    ap.add_argument("--date", type=date.fromisoformat, help="snapshot date (default: latest)")
    ap.add_argument("--sort", choices=["store", "price", "end", "name"], default="store")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--format", choices=["table", "csv", "md"], default="table")
    ap.add_argument("--sql", help="raw SQL against the `deals` view (all snapshots)")
    ap.add_argument("--stores", action="store_true", help="show stores, categories and snapshot dates")
    a = ap.parse_args()

    if not list(Path(GLOB).parent.parent.glob("*/*.parquet")):
        print(f"no snapshots under {Path(GLOB).parent.parent}; run scrape.py first", file=sys.stderr)
        return 1

    con = connect()

    if a.sql:
        emit(to_frame(con.execute(a.sql)), a.format)
        return 0

    dates = snapshot_dates(con)
    if a.stores:
        print("snapshots:", ", ".join(d.isoformat() for d in dates))
        print("stores:   ", ", ".join(r[0] for r in con.execute(
            "SELECT DISTINCT store FROM deals ORDER BY 1").fetchall()))
        print("categories:")
        for (c, n) in con.execute(
            "SELECT category, count(DISTINCT deal_id) FROM deals WHERE snapshot_date = ? GROUP BY 1 ORDER BY 1",
            [dates[-1]]).fetchall():
            print(f"  {c:<45} {n}")
        return 0

    snap = a.date or dates[-1]
    if snap not in dates:
        print(f"no snapshot for {snap}; available: {', '.join(d.isoformat() for d in dates)}", file=sys.stderr)
        return 1
    earlier = [d for d in dates if d < snap]
    prev = earlier[-1] if earlier else None

    sql, params = build_query(a, snap, prev)
    emit(to_frame(con.execute(sql, params)), a.format)
    return 0


if __name__ == "__main__":
    sys.exit(main())
