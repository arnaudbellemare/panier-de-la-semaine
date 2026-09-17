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

Product descriptions and notes are French flyer text (≈2,000 a week, ≈100 new a day). They are translated once and
cached in data/translations/fr-en.json (committed, so a run only translates what is new); web.py reads the cache
(no ML dependency) and ships the names in web/deals-en.js.

Two backends:
- Claude (claude-haiku-4-5, ≈0,20 $ a week) when ANTHROPIC_API_KEY is set: knows Québec grocery vocabulary
  (gruau = oats, créneux = crunchy, sous-vide = vacuum-packed). Strings first translated offline are upgraded when
  the key appears (data/translations/mt.json lists them).
- Offline Helsinki-NLP opus-mt-fr-en (MarianMT, ~300 MB, CPU, no key, no cost) otherwise, with a glossary of
  flyer terms and a few output fixes for its known slips.

    uv run --script translate.py            # translate the latest snapshot's new strings
    uv run --script translate.py --dry-run  # only report what is missing

Guards: a translation that is empty or three times longer than the source is dropped so the page falls back to the
French name; one identical to the source (Bacon, Tacos) is cached as is so it is never asked again.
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
MT_LIST = ROOT / "data" / "translations" / "mt.json"   # sources translated offline, to upgrade when Claude is available
MODEL = "Helsinki-NLP/opus-mt-fr-en"
MODEL_DIR = ROOT / "data" / "models" / "hf"
CLAUDE_MODEL = os.environ.get("TRANSLATE_MODEL", "claude-haiku-4-5-20251001")
log = logging.getLogger("translate")

# exact strings the offline model gets wrong (case-insensitive on the whole string)
GLOSSARY = {"gruau": "Oats", "confiture": "Jam", "galettes": "Cookies", "grignotines": "Snacks", "emballage sous-vide": "Vacuum-packed",
            "gel à raser": "Shaving gel", "crème de champignons": "Cream of mushroom", "coeurs de laitue romaine": "Romaine lettuce hearts",
            "cœurs de laitue romaine": "Romaine lettuce hearts", "beurre d'arachide créneux": "Crunchy peanut butter",
            "beurre d'arachide crémeux": "Creamy peanut butter", "tourtière": "Tourtière (meat pie)", "poutine": "Poutine",
            "pain de ménage": "Homestyle bread", "crème sure": "Sour cream", "fromage en grains": "Cheese curds", "pâté chinois": "Shepherd's pie",
            "moules": "Mussels", "moules fraîches": "Fresh mussels", "pétoncles": "Scallops", "goberge": "Pollock", "aiglefin": "Haddock",
            "doré": "Walleye", "bar rayé": "Striped bass", "boeuf haché mi-maigre": "Medium ground beef", "bœuf haché mi-maigre": "Medium ground beef",
            "boeuf haché maigre": "Lean ground beef", "bœuf haché maigre": "Lean ground beef", "boeuf haché extra-maigre": "Extra-lean ground beef"}
# (source pattern, output pattern, replacement): word-level slips of the offline model, applied only when the source matches
FIXES = [(r"biologique", r"\b[Bb]iological\b", lambda m: "Organic" if m.group(0)[0] == "B" else "organic"),
         (r"arachide", r"\b[Gg]roundnut", lambda m: "Peanut" if m.group(0)[0] == "G" else "peanut"),
         (r"filets? de", r"\bnet\b", lambda m: "fillet"), (r"filets? de", r"\bnets\b", lambda m: "fillets"),
         (r"rôti", r"\brôti\b", lambda m: "roast"), (r"simili", r"\b[Ss]imili\b", lambda m: "Imitation" if m.group(0)[0] == "S" else "imitation"),
         (r"nature", r"\bnature\b", lambda m: "plain"), (r"antisudorifique", r"\b[Aa]nti-sudorific\b", lambda m: "Antiperspirant" if m.group(0)[0] == "A" else "antiperspirant"),
         (r"romaine", r"\bRoman lettuce\b", lambda m: "Romaine lettuce"), (r"pêche", r"\bfishing\b", lambda m: "the catch"),
         (r"porc", r"\b[Pp]ig\b", lambda m: "Pork" if m.group(0)[0] == "P" else "pork"), (r"moules", r"\b[Mm]ou?lds\b", lambda m: "Mussels" if m.group(0)[0] == "M" else "mussels"),
         (r"décongel", r"\b[Uu]nfrozen\b", lambda m: "Thawed" if m.group(0)[0] == "U" else "thawed"), (r"crevettes", r"\b[Pp]rawns?\b", lambda m: ("Shrimp" if m.group(0)[0] == "P" else "shrimp")),
         (r"pétoncle", r"\b[Ss]callop", lambda m: m.group(0)), (r"haché", r"\b[Cc]hopped\b", lambda m: "Ground" if m.group(0)[0] == "C" else "ground"),
         (r"mi-maigre", r"\b[Hh]alf-lean\b|\b[Ss]emi-lean\b", lambda m: "Medium")]

# flyer shorthands the model does not know; expanded before translation, so "Longe de porc dés." reads right
PRE = [(re.compile(r"\bdés\.", re.I), "désossée"), (re.compile(r"\bpqt\b", re.I), "paquet"), (re.compile(r"\bch\.", re.I), "chacun"),
       (re.compile(r"\bcert\.", re.I), "certifié"), (re.compile(r"\bbio\b", re.I), "biologique"), (re.compile(r"\bsurg\.", re.I), "surgelé")]
# what should stay as it was written (brands and formats are separate fields, but a few land in the description)
KEEP = re.compile(r"^\s*(?:\d[\d.,]*\s*(?:g|kg|ml|l|lb|oz|un|x)\b.*|[A-Z0-9 .&'-]{2,12})\s*$")


def load_cache() -> dict[str, str]:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict[str, str], mt_sources: set[str]) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(dict(sorted(cache.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    MT_LIST.write_text(json.dumps(sorted(mt_sources & set(cache)), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


def load_mt_sources() -> set[str]:
    return set(json.loads(MT_LIST.read_text(encoding="utf-8"))) if MT_LIST.exists() else set()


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
        return src  # same word in both languages (Bacon, Tacos, brand-like names): cached as is, never re-asked
    out = out[0].upper() + out[1:]
    return out


def fix_mt(src: str, out: str) -> str:
    for src_pat, out_pat, repl in FIXES:
        if re.search(src_pat, src, re.I):
            out = re.sub(out_pat, repl, out)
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


def translate_offline(missing: list[str], batch_size: int = 32) -> dict[str, str]:
    """Helsinki-NLP opus-mt-fr-en on CPU; glossary first, model for the rest, then the known-slip fixes."""
    out: dict[str, str] = {}
    todo = []
    for s in missing:
        g = GLOSSARY.get(s.lower())
        (out.__setitem__(s, g) if g else todo.append(s))
    if not todo:
        return out
    import transformers
    from transformers import MarianMTModel, MarianTokenizer
    import torch
    transformers.logging.set_verbosity_error()
    torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    tok = MarianTokenizer.from_pretrained(MODEL, cache_dir=str(MODEL_DIR))
    model = MarianMTModel.from_pretrained(MODEL, cache_dir=str(MODEL_DIR)).eval()
    for i in range(0, len(todo), batch_size):
        batch = todo[i:i + batch_size]
        for src, tr in zip(batch, translate_batch(model, tok, batch)):
            en = clean(src, fix_mt(src, tr))
            if en:
                out[src] = en
        log.info("offline: translated %d / %d", min(i + batch_size, len(todo)), len(todo))
    return out


CLAUDE_SYSTEM = """You translate product names and promo notes from Québec grocery and pharmacy flyers (French) into Canadian English for a deals website.
Rules: keep brand names, formats, numbers, units and dollar amounts exactly as written (but write prices as $3.99); use everyday grocery-store English
(gruau = oats, créneux = crunchy, crémeux = creamy, sous-vide = vacuum-packed, dés./désossé = boneless, avec os = bone-in, entier = whole,
biologique = organic, surgelé = frozen, en grains = curds, pour les membres = for members, points en prime = bonus points, du Québec = from Québec);
keep Québec dish names (tourtière, poutine) as is; no explanations, no quotes.
Answer with a JSON array of strings, same length and order as the input array, nothing else."""


def translate_claude(missing: list[str], batch_size: int = 80) -> dict[str, str]:
    """Claude Haiku through the Messages API; a batch that fails twice is left for the offline model."""
    import requests
    key = os.environ["ANTHROPIC_API_KEY"]
    out: dict[str, str] = {}
    for i in range(0, len(missing), batch_size):
        batch = missing[i:i + batch_size]
        body = {"model": CLAUDE_MODEL, "max_tokens": 4000, "system": CLAUDE_SYSTEM,
                "messages": [{"role": "user", "content": json.dumps(batch, ensure_ascii=False)}]}
        for attempt in (1, 2):
            try:
                r = requests.post("https://api.anthropic.com/v1/messages", timeout=120,
                                  headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}, json=body)
                if r.status_code in (429, 500, 502, 503, 529):
                    raise RuntimeError(f"HTTP {r.status_code}")
                r.raise_for_status()
                text = "".join(b.get("text", "") for b in r.json()["content"])
                arr = json.loads(text[text.index("["):text.rindex("]") + 1])
                if len(arr) != len(batch):
                    raise ValueError(f"{len(arr)} answers for {len(batch)} strings")
                for src, tr in zip(batch, arr):
                    en = clean(src, str(tr))
                    if en:
                        out[src] = en
                break
            except Exception as e:
                log.warning("claude batch %d attempt %d: %s", i // batch_size, attempt, e)
        log.info("claude: translated %d / %d", min(i + batch_size, len(missing)), len(missing))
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
    cache = load_cache(); mt_sources = load_mt_sources()
    wanted = strings_to_translate(df)
    claude = bool(os.environ.get("ANTHROPIC_API_KEY"))
    missing = [s for s in wanted if s not in cache]
    upgrade = [s for s in wanted if s in cache and s in mt_sources] if claude else []
    log.info("%d distinct strings, %d cached, %d to translate, %d offline ones to upgrade with Claude", len(wanted), len(wanted) - len(missing), len(missing), len(upgrade))
    if a.dry_run or not (missing or upgrade):
        for s in missing[:20]:
            print(s)
        return 0
    todo = missing + upgrade[:1500]
    done: dict[str, str] = {}
    if claude:
        done = translate_claude(todo)
        mt_sources -= set(done)
    left = [s for s in todo if s not in done and s not in cache]
    if left:
        offline = translate_offline(left)
        mt_sources |= set(offline); done.update(offline)
    cache.update(done)
    save_cache(cache, mt_sources)
    log.info("cache: %d entries (%d offline) → %s", len(cache), len(mt_sources & set(cache)), CACHE.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
