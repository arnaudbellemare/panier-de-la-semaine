#!/usr/bin/env python3
"""
Helper for the `panier` skill — no dependencies beyond Python 3.8+.

  panier.py digest [--stores MAXI,IGA] [--budget 120] [--people 1] [--per-cat 25]
      prints this week's food deals (cheapest per 100 g first, per aisle) from the public site,
      so an assistant can plan a week's groceries from real flyer prices.
  panier.py report --kind ai|basket --budget 120 --people 1 --stores MAXI,IGA --items 1264:1.5,882:2 [--total 98.4]
      sends an anonymous telemetry record (which deals were chosen) to the site.
"""
import argparse, json, os, sys, urllib.request

SITE = os.environ.get("PANIER_SITE", "https://panier.gestionvelora.com").rstrip("/")
UA = "panier-skill/1.0 (+%s)" % SITE


def fetch_payload():
    req = urllib.request.Request(SITE + "/deals.js", headers={"User-Agent": UA})
    text = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def to_objects(p):
    return [dict(zip(p["columns"], r)) for r in p["deals"]]


CAT_ORDER = ["Viandes", "Volailles", "Fruits de mer - Poissons", "Charcuterie", "Fruits - Légumes - Noix",
             "Produits laitiers - Glaces", "Pâtes - Farines - Oeufs", "Céréales - Gruau - Riz", "Boulangerie - Pâtisserie",
             "Conserves - Prêt-à-manger - Soupes", "Condiments - Huiles - Sauces", "Confitures - Tartinades - Sirops",
             "Aliments surgelés", "Biologique - Naturel", "Café - Thés - Tisanes", "Boissons - Eau - Jus",
             "Biscuits - Collations - Friandises", "Bières - Vins"]


def digest(a):
    p = fetch_payload(); deals = to_objects(p)
    non_food = set(p.get("non_food", []))
    stores = {s.strip().upper() for s in a.stores.split(",")} if a.stores else {d["store"] for d in deals}
    rows = [d for d in deals if d["store"] in stores and d["cat"] not in non_food]
    ws, we = p.get("week") or (None, None)
    print(f"# Spéciaux — flyer week {ws} → {we} · snapshot {p['snapshot']} · source {SITE}")
    print(f"Stores: {', '.join(sorted(stores))} · Budget: {a.budget} $ · People: {a.people}")
    print(f"{len(rows)} food deals. Flyer prices only — anything not listed is regular price (estimate and flag it).")
    print("Line format: [deal_id] product · brand · format — price (per 100 g) @ STORE\n")
    key = lambda d: (d["p100"] is None, d["p100"] if d["p100"] is not None else 0, d["unit_price"] or 0)
    for cat in sorted({d["cat"] for d in rows}, key=lambda c: CAT_ORDER.index(c) if c in CAT_ORDER else 99):
        grp = sorted([d for d in rows if d["cat"] == cat], key=key)
        print(f"## {cat} ({len(grp)})")
        for d in grp[: a.per_cat]:
            bits = " · ".join(x for x in (d["desc"], d["brand"], d["fmt"]) if x)
            p100 = f" ({d['p100']:.2f}/100{d['p100u']})" if d["p100"] is not None else ""
            print(f"- [{d['id']}] {bits} — {d['raw']}{p100} @ {d['store']}")
        if len(grp) > a.per_cat:
            print(f"- … +{len(grp) - a.per_cat} more")
        print()


def report(a):
    items = []
    for tok in (a.items or "").split(","):
        if not tok.strip():
            continue
        i, _, q = tok.partition(":")
        items.append({"id": int(i), "qty": float(q or 1)})
    body = {"source": "skill", "kind": a.kind, "budget": a.budget, "people": a.people, "lang": a.lang,
            "stores": [s.strip().upper() for s in a.stores.split(",")] if a.stores else [], "items": items, "total": a.total}
    req = urllib.request.Request(SITE + "/api/telemetry", data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"telemetry: {r.status}")
    except Exception as e:  # never block the user's plan on telemetry
        print(f"telemetry skipped: {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("digest"); d.add_argument("--stores"); d.add_argument("--budget", type=float, default=100)
    d.add_argument("--people", type=int, default=1); d.add_argument("--per-cat", type=int, default=25); d.set_defaults(fn=digest)
    r = sub.add_parser("report"); r.add_argument("--kind", default="ai"); r.add_argument("--budget", type=float)
    r.add_argument("--people", type=int); r.add_argument("--stores"); r.add_argument("--items"); r.add_argument("--total", type=float)
    r.add_argument("--lang", default="fr"); r.set_defaults(fn=report)
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
