// Shared by the page (web/index.html) and the API (functions/api/plan.js):
// turns the deals payload + household choices into the prompt Claude plans from.

export const CAT_ORDER = ["Viandes", "Volailles", "Fruits de mer - Poissons", "Charcuterie", "Fruits - Légumes - Noix",
  "Produits laitiers - Glaces", "Pâtes - Farines - Oeufs", "Céréales - Gruau - Riz", "Boulangerie - Pâtisserie",
  "Conserves - Prêt-à-manger - Soupes", "Condiments - Huiles - Sauces", "Confitures - Tartinades - Sirops",
  "Aliments surgelés", "Biologique - Naturel", "Café - Thés - Tisanes", "Boissons - Eau - Jus",
  "Biscuits - Collations - Friandises", "Bières - Vins", "Soins du corps - Beauté", "Produits ménagers",
  "Produits pour les bébés", "Produits pour les animaux", "Contenants - Outils - Papiers", "Divers"];

export const catRank = c => { const i = CAT_ORDER.indexOf(c); return i < 0 ? 99 : i; };
const nz = v => v == null ? Infinity : v;

export function toObjects(payload) {
  return payload.deals.map(r => Object.fromEntries(payload.columns.map((c, i) => [c, r[i]])));
}

export function dealLine(d) {
  const p100 = d.p100 != null ? ` (${d.p100.toFixed(2)}/100${d.p100u})` : "";
  return `- ${[d.desc, d.brand, d.fmt].filter(Boolean).join(" · ")} : ${d.raw}${p100} @ ${d.store}`;
}

function digest(deals, stores, nonFood, perCat) {
  const sel = deals.filter(d => stores.has(d.store) && !nonFood.has(d.cat)).sort((a, b) => nz(a.unit_price) - nz(b.unit_price));
  const groups = new Map();
  for (const d of sel) { if (!groups.has(d.cat)) groups.set(d.cat, []); groups.get(d.cat).push(d); }
  const lines = []; let n = 0;
  for (const [cat, list] of [...groups].sort((a, b) => catRank(a[0]) - catRank(b[0]))) {
    lines.push(`\n## ${cat} (${list.length})`);
    for (const d of list.slice(0, perCat)) { lines.push(dealLine(d)); n++; }
    if (list.length > perCat) lines.push(`- … +${list.length - perCat} more`);
  }
  return { text: lines.join("\n"), n };
}

const RULES = {
  fr: `Tu es un planificateur de repas pour un ménage du Québec. Tu bâtis un menu de la semaine à partir des spéciaux des circulaires fournis.

Règles :
- Chaque repas s'appuie sur des spéciaux de la liste ; privilégie les protéines et légumes les moins chers au 100 g, et réutilise les ingrédients d'un repas à l'autre (une longe de 2 kg fait trois soupers, pas un).
- Tout ce qui n'est pas dans la liste est au prix régulier : estime-le et marque-le (rég., est.). Ne présente jamais une estimation comme un prix de circulaire.
- Les quantités sont tes estimations ; dis-le une fois. Pour les items au poids, indique le poids supposé.
- Semaine réaliste : surtout ≤ 45 min, au plus un repas « projet ».
- Vise un total ≤ budget avec 5–8 % de marge. Si impossible, dis-le et donne le plan le plus proche.
- Les items « que je veux absolument » doivent apparaître dans le menu et la liste.
- N'utilise pas de tiret cadratin (—) ; préfère la virgule, le deux-points ou le point.

Réponds en français, en Markdown, exactement dans cet ordre :
1. Une ligne de résumé : total vs budget, magasins, dates.
2. **Menu**, tableau : Jour | Plat | Spéciaux utilisés | Coût est.
3. **Liste d'épicerie**, par magasin, une ligne par item « item : qté : prix (circulaire | rég., est.) », sous-total par magasin, total, marge.
4. **Recettes**, une par souper : portions, temps total, ingrédients avec quantités, puis 4 à 7 étapes numérotées de préparation et de cuisson (température, durée, indice de cuisson). Max ~120 mots par recette.
5. Deux ou trois notes : restes, à congeler, à vérifier en magasin.`,
  en: `You are a meal planner for a Québec household. You build a week's menu from the flyer deals provided.

Rules:
- Anchor every meal on deals from the list; prefer the cheapest per-100 g proteins and produce, and reuse ingredients across meals (a 2 kg loin is three dinners, not one).
- Anything not in the list is regular price: estimate it and mark it (reg., est.). Never present an estimate as a flyer price.
- Quantities are your estimates; say so once. For weight items, state the assumed weight.
- Realistic weeknights: mostly ≤ 45 min, at most one project meal.
- Target total ≤ budget with 5–8 % headroom. If impossible, say so and give the closest plan.
- "Must-have" items must appear in the menu and the list.
- Do not use em dashes (—); use commas, colons or periods instead.

Answer in English, in Markdown, exactly in this order:
1. One summary line: total vs budget, stores, dates.
2. **Menu**, table: Day | Dish | Deals used | Est. cost
3. **Shopping list**, grouped by store, one line per item "item : qty : price (flyer | reg., est.)", subtotal per store, total, headroom.
4. **Recipes**, one per dinner: servings, total time, ingredients with quantities, then 4–7 numbered preparation and cooking steps (temperature, time, doneness cue). Max ~120 words each.
5. Two or three notes: leftovers, what to freeze, what to double-check in store.`,
};

/**
 * @param payload  the deals.js object (deals rows, columns, non_food, week, household)
 * @param o        {budget, people, meals, notes, stores: string[], lang: "fr"|"en", favorites: number[], maxChars?}
 * @returns {system, user, n, stores}
 */
export function buildPrompt(payload, o) {
  const deals = toObjects(payload);
  const nonFood = new Set(payload.non_food || []);
  const known = new Set(deals.map(d => d.store));
  const stores = new Set((o.stores || []).filter(s => known.has(s)));
  if (!stores.size) known.forEach(s => stores.add(s));
  const lang = o.lang === "en" ? "en" : "fr";
  const H = payload.household || {};
  const [wS, wE] = payload.week || [];
  const budget = Math.min(Math.max(Number(o.budget) || H.budget || 100, 10), 5000);
  const people = Math.min(Math.max(Math.round(Number(o.people) || H.people || 1), 1), 12);
  const meals = String(o.meals || H.meals || "7 dinners").slice(0, 80);
  const notes = String(o.notes || "").slice(0, 400);
  const favIds = new Set((o.favorites || []).slice(0, 40).map(Number));
  const favs = deals.filter(d => favIds.has(d.id) && stores.has(d.store)).map(dealLine).join("\n");
  const maxChars = o.maxChars || 58000;

  let perCat = 30, dg = digest(deals, stores, nonFood, perCat);
  while (dg.text.length + favs.length > maxChars - 3000 && perCat > 6) { perCat -= 4; dg = digest(deals, stores, nonFood, perCat); }

  const st = [...stores].join(", ");
  const staples = (H.staples || []).join(", ");
  const user = lang === "fr"
    ? `Semaine des circulaires : ${wS} → ${wE}.
Ménage : ${people} personne(s). Repas à couvrir : ${meals}. Budget : ${budget} $ CAD, tout inclus.
Notes du ménage : ${notes || "-"}.
Toujours en réserve (jamais sur la liste, coût 0) : ${staples || "-"}.
Magasins choisis : ${st}.
${favs ? `\nItems que je veux absolument (déjà choisis dans les circulaires) :\n${favs}\n` : ""}
Spéciaux (les moins chers en premier par rayon ; format : produit · marque · format, prix @ MAGASIN) :
${dg.text}`
    : `Flyer week: ${wS} → ${wE}.
Household: ${people} person(s). Meals to cover: ${meals}. Budget: ${budget} $ CAD, all in.
Household notes: ${notes || "-"}.
Always on hand (never on the list, cost 0): ${staples || "-"}.
Stores selected: ${st}.
${favs ? `\nItems I definitely want (already picked from the flyers):\n${favs}\n` : ""}
Deals (cheapest first per aisle; format: product · brand · format, price @ STORE):
${dg.text}`;

  return { system: RULES[lang], user, n: dg.n, stores: [...stores], budget, people, lang };
}
