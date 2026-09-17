#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["polars>=1.0", "torch>=2.2", "transformers>=4.44", "sentencepiece>=0.2", "sacremoses>=0.1"]
#
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
#
# [tool.uv.sources]
# torch = { index = "pytorch-cpu" }
# ///
"""English product names for the /en/ page.

Product descriptions and notes are French flyer text (≈2,000 a week, ≈100 new a day). They are translated once, offline,
with the Helsinki-NLP opus-mt-fr-en model (MarianMT, ~300 MB, CPU, no API key, no cost) and cached in
data/translations/fr-en.json, which is committed so a run only translates what is new. web.py reads the cache
(no ML dependency) and ships the names in web/deals-en.js.

    uv run --script translate.py            # translate the latest snapshot's new strings
    uv run --script translate.py --dry-run  # only report what is missing

Guards: numbers, units and brands come out of MarianMT unchanged in practice; a translation that is empty,
three times longer than the source or identical modulo case is dropped so the page falls back to the French name.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "translations" / "fr-en.json"
MODEL = "Helsinki-NLP/opus-mt-fr-en"
MODEL_DIR = ROOT / "data" / "models" / "hf"
log = logging.getLogger("translate")

# flyer shorthands the model does not know; expanded before translation, so "Longe de porc dés." reads right
PRE = [(re.compile(r"\bdés\.", re.I), "désossée"), (re.compile(r"\bpqt\b", re.I), "paquet"), (re.compile(r"\bch\.", re.I), "chacun"),
       (re.compile(r"\bcert\.", re.I), "certifié"), (re.compile(r"\bbio\b", re.I), "biologique"), (re.compile(r"\bsurg\.", re.I), "surgelé")]
# what should stay as it was written (brands and formats are separate fields, but a few land in the description)
KEEP = re.compile(r"^\s*(?:\d[\d.,]*\s*(?:g|kg|ml|l|lb|oz|un|x)\b.*|[A-Z0-9 .&'-]{2,12})\s*$")


def load_cache() -> dict[str, str]:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict[str, str]) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(dict(sorted(cache.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


def page_note(note: str | None, brand: str | None) -> str:
    """The note as the page shows it: the leading brand repeat dropped (same rule as web.py)."""
    note = note or ""; brand = brand if brand and brand != "---" else ""
    if brand and note.startswith(brand):
        note = note[len(brand):].lstrip(" |")
    return note


def note_segments(note: str) -> list[tuple[str, str]]:
    """'* Du Québec | * 2 $ d'économie' → [('* ', "Du Québec"), ('* ', "2 $ d'économie")]: segments are translated
    separately so the few hundred distinct phrases cover thousands of notes."""
    out = []
    for seg in note.split(" | "):
        seg = seg.strip()
        if not seg:
            continue
        mark = "* " if seg.startswith("* ") else ""
        out.append((mark, seg[len(mark):].strip()))
    return out


def strings_to_translate(df) -> list[str]:
    """Distinct descriptions + note segments of the snapshot, minus what should stay verbatim."""
    vals = set(v.strip() for v in df["description"].drop_nulls().to_list() if v and v.strip())
    for note, brand in df.select("note", "brand").iter_rows():
        for _, seg in note_segments(page_note(note, brand)):
            vals.add(seg)
    vals.discard("---")
    return sorted(v for v in vals if not KEEP.match(v))


def clean(src: str, out: str) -> str | None:
    out = out.strip().strip('"').strip()
    if not out or len(out) > 3 * len(src) + 10:
        return None
    if out.lower() == src.lower():
        return None
    out = out[0].upper() + out[1:]
    return out


def translate_batch(model, tok, batch: list[str]) -> list[str]:
    import torch
    src = []
    for s in batch:
        for p, r in PRE:
            s = p.sub(r, s)
        src.append(s)
    enc = tok(src, return_tensors="pt", padding=True, truncation=True, max_length=96)
    with torch.no_grad():
        gen = model.generate(**enc, num_beams=4, max_new_tokens=96)
    return tok.batch_decode(gen, skip_special_tokens=True)


def translate_all(missing: list[str], batch_size: int = 32) -> dict[str, str]:
    from transformers import MarianMTModel, MarianTokenizer
    import torch
    torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    tok = MarianTokenizer.from_pretrained(MODEL, cache_dir=str(MODEL_DIR))
    model = MarianMTModel.from_pretrained(MODEL, cache_dir=str(MODEL_DIR)).eval()
    out: dict[str, str] = {}
    for i in range(0, len(missing), batch_size):
        batch = missing[i:i + batch_size]
        for src, tr in zip(batch, translate_batch(model, tok, batch)):
            en = clean(src, tr)
            if en:
                out[src] = en
        log.info("translated %d / %d", min(i + batch_size, len(missing)), len(missing))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--date", help="snapshot date (default: latest)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be translated")
    ap.add_argument("--all", action="store_true", help="every snapshot in data/deals, not only the latest")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    sys.path.insert(0, str(ROOT))
    from menu import latest_snapshot, load_deals
    import polars as pl
    from datetime import date
    if a.all:
        df = pl.read_parquet(str(ROOT / "data" / "deals" / "**" / "*.parquet"), hive_partitioning=True)
    else:
        df = load_deals(date.fromisoformat(a.date) if a.date else latest_snapshot())
    cache = load_cache()
    wanted = strings_to_translate(df)
    missing = [s for s in wanted if s not in cache]
    log.info("%d distinct strings, %d cached, %d to translate", len(wanted), len(wanted) - len(missing), len(missing))
    if a.dry_run or not missing:
        for s in missing[:20]:
            print(s)
        return 0
    cache.update(translate_all(missing))
    save_cache(cache)
    log.info("cache: %d entries → %s", len(cache), CACHE.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
