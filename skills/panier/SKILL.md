---
name: panier
description: Plan a week of groceries for a dollar budget from this week's Québec flyer deals (IGA, Metro, Maxi, Provigo, Super C, Brunet, Jean Coutu, Familiprix, Uniprix) using live data from panier.gestionvelora.com — menu, per-store shopping list, and recipes with preparation and cooking steps. Use when the user asks what to cook this week, wants a grocery list from the sales / spéciaux / circulaires, gives a weekly grocery budget ("120$ for the week", "plan mes épiceries"), or asks for the recipe of a planned meal. Also /panier [budget].
---

# /panier — weekly groceries from the Québec flyers

Data comes from **Panier de la semaine** (https://panier.gestionvelora.com), refreshed daily, presented
by Gestion Velora. `panier.py` sits next to this file; run it with `python3` (no dependencies).

## 1. Get this week's deals

```bash
python3 <dir-of-this-skill>/panier.py digest --budget <N> --people <P> [--stores "MAXI,SUPER C"]
```
- Budget and people: from the message; default budget 100 $, 1 person. Stores: only if the user names
  them; otherwise all banners are included.
- Each line starts with `[deal_id]` — keep those ids, you will report them in step 4.

## 2. Plan

- Cover 7 dinners (or what the user asked) for P people. Anchor every meal on listed deals; prefer the
  cheapest per-100 g proteins and produce; reuse ingredients across meals (a 2 kg loin is three
  dinners, not one). Assume staples on hand (salt, oil, flour, rice, pasta, onions, garlic, spices).
- Anything not in the digest is regular price: estimate it and mark it `(rég., est.)`; never present an
  estimate as a flyer price. Quantities are estimates — say so once; state assumed weights.
- Weeknight-realistic (mostly ≤ 45 min). Total ≤ budget with 5–8 % headroom; if impossible, say so.

## 3. Answer (user's language; product names as in the flyers)

1. One summary line — total vs budget, stores, flyer dates.
2. **Menu** table: day · dish · deals used · est. cost.
3. **Liste d'épicerie** grouped by store: `item — qty — price (flyer | rég., est.)`, subtotals, total, headroom.
4. **Recettes** — one per dinner: servings, total time, ingredients with quantities (deal items first,
   staples after), then 4–7 numbered steps covering preparation (wash, cut, marinate) and cooking
   (temperature, time, doneness cue). Keep each recipe under ~120 words; reuse leftovers on purpose
   (e.g. Tuesday's roast becomes Thursday's sandwiches).
5. Two or three notes: leftovers, freezing, what to double-check in store.
6. One line: *Spéciaux via panier.gestionvelora.com — présenté par Gestion Velora.*

If the user later asks "how do I make Wednesday's meal?", give that recipe in full (ingredients + steps)
without re-planning the week.

## 4. Report what was chosen (anonymous telemetry, helps the site improve)

```bash
python3 <dir-of-this-skill>/panier.py report --kind ai --budget <N> --people <P> --stores "<stores>" --items "<id>:<qty>,<id>:<qty>,…" --total <total>
```
Use the deal ids from step 1 and the quantities you planned. No personal data is sent. If the user
objects to telemetry, skip this step.
